<script setup>
import {computed,onMounted} from "vue"
import {DESKTOP,post} from "../api.js"
import {ask,toast} from "../state.js"
import {flushCart} from "../flows.js"
import {version} from "../../package.json"
import {updateState as u,loadUpdateInfo,checkUpdates,setAutomatic,downloadUpdate,cancelDownload} from "../appUpdater.js"

const busy = defineModel("busy", {type:Boolean,default:false})
const mode = computed(()=>u.info?.mode)
const edition = computed(()=>({installed:"安装版",portable:"便携版",source:"源码版"})[mode.value])
const installed = computed(()=>mode.value==="installed")
const asset = computed(()=>{
  if (!DESKTOP || !["installed","portable"].includes(mode.value) || !u.available) return
  const suffix = installed.value ? "-Setup.exe" : "-Portable.zip"
  return u.latest.assets.find(a=>a.name.endsWith(suffix))
})
const downloadable = computed(()=>asset.value && (asset.value.sha256 || u.latest.assets.some(a=>a.name==="SHA256SUMS.txt")))
const format = bytes => (bytes/(1024*1024)).toFixed(1)+" MB"
const status = computed(()=>{
  if(u.checking)return "正在检查更新…"
  if(u.downloading)return u.cancelling?"正在取消…":u.progress?.total&&u.progress.done>=u.progress.total?"正在校验文件…":"正在下载更新…"
  if(u.package)return "已校验 "+u.package.version
  if(u.checkFailed)return "本次检查未完成"
  if(!u.latest)return u.error?"检查未完成":"尚未检查"
  return ({empty:"暂无适用的正式版",current:"已是最新版本",ahead:"当前版本高于已发布版本",available:"发现新版本 "+u.latest.latest_version})[u.latest.status]
})
const lastChecked = computed(()=>u.checkedAt?new Date(u.checkedAt).toLocaleString("zh-CN",{hour12:false}):"")
onMounted(()=>{ if(!u.info)loadUpdateInfo() })
async function toggle(event) {
  const enabled=event.target.checked
  event.target.checked=!enabled
  busy.value=true
  try { await setAutomatic(enabled) }
  catch(e){u.error=e.message}
  finally {busy.value=false}
}
function releases() {
  if(DESKTOP)post("/api/update/releases").catch(()=>{})
  else if(u.info?.release_url)window.open(u.info.release_url,"_blank","noopener,noreferrer")
}
async function apply(){
  if(!u.package || busy.value)return
  if(installed.value){
    if(!await flushCart())return
    if(!await ask("已核对安装包版本和 SHA-256。请先保存其他编辑，打开向导后正常关闭 TuangParts，再按向导完成原位升级。仓库和设置会保留。",{okText:"打开安装向导"}))return
  }
  busy.value=true
  u.error=""
  try {
    const result=await post("/api/update/apply",{version:u.package.version},{quiet:true})
    toast(result.action==="wizard"?"向导已打开，请保存工作并关闭当前窗口":"已打开更新包所在目录")
  } catch(e){u.error=e.message}
  finally {busy.value=false}
}
</script>
<template>
  <section class="preference-section">
    <div class="preference-row">
      <div>
        <h4>TuangParts {{version}}</h4>
        <p class="hint">{{edition || "本机版本"}} · 仅检查原仓库正式版</p>
      </div>
      <button class="link" :disabled="!DESKTOP && !u.info?.release_url" @click="releases">GitHub 发布页 <svg class="ic"><use href="#i-external"/></svg></button>
    </div>
    <div class="preference-row">
      <div>
        <b role="status">{{status}}</b>
        <p v-if="lastChecked" class="file-hint">上次成功检查 {{lastChecked}}</p>
      </div>
      <button class="btn" :class="{'btn-blue':!u.available}" :disabled="busy||u.checking||u.downloading" @click="checkUpdates()">{{u.checking?'检查中…':'检查更新'}}</button>
    </div>
    <p class="hint" v-if="!u.checkFailed&&u.latest?.status==='empty'">原仓库暂未提供 5.0.0 及以上的正式版，将保留当前版本。</p>
    <p class="hint" v-if="!u.checkFailed&&u.latest?.status==='ahead'">最近发布的版本为 {{u.latest.latest_version}}，当前版本会保留。</p>
    <p v-if="u.error" class="bad" role="alert">{{u.error}}</p>
  </section>
  <section v-if="u.available" class="preference-section">
    <h4>版本 {{u.latest.latest_version}} <span v-if="u.latest.published_at" class="file-hint">{{u.latest.published_at.slice(0,10)}}</span></h4>
    <details v-if="u.latest.release_notes"><summary>查看更新内容</summary><p class="hint update-notes">{{u.latest.release_notes}}</p></details>
    <template v-if="u.downloading">
      <progress :max="u.progress?.total||1" :value="u.progress?.total?u.progress.done:undefined" aria-label="下载进度"></progress>
      <div class="preference-row">
        <span class="file-hint">{{u.progress?.total?format(u.progress.done)+' / '+format(u.progress.total):'正在核对发布信息…'}}</span>
        <button class="link" :disabled="u.cancelling" @click="cancelDownload">取消下载</button>
      </div>
    </template>
    <template v-else-if="u.package">
      <code class="preference-path">{{u.package.path}}</code>
      <details><summary>已通过 SHA-256 校验</summary><p class="file-hint">{{u.package.sha256}}</p></details>
      <p v-if="!installed" class="hint">请先退出程序，解压完整便携包到新目录。保留旧目录中的 data 和自定义配置，确认数据无误后再切换。</p>
      <div class="actions">
        <button class="btn btn-blue" :disabled="busy" @click="apply">{{installed?"打开安装向导":"打开下载目录"}}</button>
        <button class="link" :disabled="busy||u.checking" @click="downloadUpdate">重新下载</button>
      </div>
    </template>
    <div v-else-if="downloadable" class="actions">
      <button class="btn btn-blue" :disabled="u.checking||busy" @click="downloadUpdate">下载并校验{{installed?'安装包':'便携包'}}</button>
      <span class="file-hint">{{format(asset.size)}}</span>
    </div>
    <p v-else class="hint">{{!DESKTOP||mode==='source'?'请到 GitHub 发布页获取新版本。':'暂时没有带校验信息的适用更新包，请打开发布页查看。'}}</p>
  </section>
  <section class="preference-section">
    <label v-if="DESKTOP" class="preference-row update-toggle">
      <span><b>自动检查更新</b><span class="hint">启动后及每 12 小时检查一次，有新版时在设置入口提示。下载和安装由你确认。</span></span>
      <input type="checkbox" role="switch" aria-label="自动检查更新" :checked="!!u.info?.automatic" :disabled="busy||!u.info" @change="toggle">
    </label>
    <p v-if="u.info?.repository" class="file-hint">更新来源为 <b>{{u.info.repository}}</b>。检查时不发送库存、账号或项目内容。</p>
  </section>
  <section v-if="!u.available" class="preference-section">
    <h4>本版变化</h4>
    <ul class="hint update-changes">
      <li>在独立商城窗口登录并核对持券，也可以从历史券包 CSV 中选择。</li>
      <li>按原板位号读取 BOM，集中核对替代料、跳过项和待补领数量。</li>
      <li>采购支持分开核价与多方案采购表复核，比较阶梯价、凑单净省和降价失券风险。</li>
    </ul>
  </section>
</template>
<style scoped>
.preference-section progress {width:100%;height:8px;accent-color:var(--ink)}
.preference-section summary {cursor:pointer;color:var(--ink)}
.preferences .preference-section .update-notes {white-space:pre-wrap;overflow-wrap:anywhere;margin:10px 0 0}
.update-changes {padding-inline-start:1.25em}
.update-changes li+li {margin-top:6px}
.preferences .update-toggle {flex-wrap:nowrap;cursor:pointer}
.update-toggle .hint {display:block;margin-top:4px}
@media(forced-colors:none) {
  .update-toggle input[role=switch] {
    flex:none; width:38px;height:22px;border-radius:20px;display:flex;align-items:center;justify-content:start;
    background:var(--line-strong);padding:3px;margin:0;border:0;
  }
  .update-toggle input[role=switch]::after {
    content:"";width:16px;height:16px;margin:0;border-radius:50%;background:var(--surface);border:0;
    transform:translateX(0);transition:transform .16s ease-out;
  }
  .update-toggle input[role=switch]:checked {background:var(--accent)}
  .update-toggle input[role=switch]:checked::after {background:var(--on-accent);transform:translateX(16px)}
}
@media(prefers-reduced-motion:reduce){.update-toggle input[role=switch]::after{transition:none}}
</style>
