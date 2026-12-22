import {reactive} from "vue"
import {DESKTOP, get, post} from "./api.js"
import {state} from "./state.js"

const quiet = {quiet:true}
export const updateState = reactive({
  info:null, latest:null, checking:false, checkedAt:0, available:false, error:"", checkFailed:false,
  package:null, downloading:false, progress:null, cancelling:false
})
const u = updateState
const PERIOD = 12*60*60*1000
let periodic, loading, running = false

// 从上次检查完成时计时。启动延迟和网络耗时不能让首次定时检查跨到第二天。
function schedule(delay = PERIOD) {
  clearTimeout(periodic)
  if (!running || u.info?.automatic === false) return
  periodic = setTimeout(() => {
    if (u.downloading || u.package) schedule()
    else if (!u.checking) checkUpdates(true)
  }, delay)
}
export async function loadUpdateInfo() {
  if (loading) return loading
  loading = get("/api/update", null, quiet).then(info => {
    u.info = info
    return info
  }).catch(e => { u.error = e.message; return null }).finally(()=>{loading = null})
  return loading
}

export async function checkUpdates(automatic=false) {
  if (u.checking || u.downloading) return
  u.checking = true
  u.checkFailed = false
  u.error = ""
  try {
    const info = u.info || await loadUpdateInfo()
    if (!info || automatic && !info.automatic) return
    const result = await get("/api/update/latest", null, quiet)
    if (automatic && !u.info?.automatic) return
    u.latest = result
    u.available = !!result.has_update
    if (u.package?.version !== result.latest_version) u.package = null
    u.checkedAt = Date.now()
  } catch(e) { u.error = e.message; u.checkFailed = true }
  finally { u.checking = false; schedule() }
}

export function startUpdateChecks() {
  if (!DESKTOP) return
  running = true
  schedule(u.checkedAt ? Math.max(0, PERIOD - (Date.now() - u.checkedAt)) : 6000)
}

export function stopUpdateChecks() {
  running = false
  clearTimeout(periodic)
}

export async function setAutomatic(enabled) {
  const {settings} = await post("/api/settings",{auto_update:enabled},quiet)
  state.settings = settings
  u.info.automatic = settings.auto_update
  if (enabled && !u.checkedAt && !u.downloading) checkUpdates(true)
  else schedule(u.checkedAt ? Math.max(0, PERIOD - (Date.now() - u.checkedAt)) : PERIOD)
}

export async function downloadUpdate() {
  if (!DESKTOP || !u.available || u.downloading || u.checking) return
  u.downloading = true
  u.error = ""
  u.package = u.progress = null
  let polling = false
  const poll = setInterval(async () => {
    if (polling) return
    polling = true
    try {
      const progress = await get("/api/update/progress",null,quiet)
      if (u.downloading && progress.active) u.progress = progress
    } catch {} finally { polling = false }
  },500)
  try {
    const data = await post("/api/update/download", {version:u.latest.latest_version}, quiet)
    u.package = data.package
  } catch (e) { u.error = e.message }
  finally {
    clearInterval(poll)
    u.downloading = u.cancelling = false
    u.progress = null
  }
}

export async function cancelDownload() {
  u.cancelling = true
  try { await post("/api/update/cancel",{},quiet) }
  catch (e) { u.error = e.message; u.cancelling = false }
}
