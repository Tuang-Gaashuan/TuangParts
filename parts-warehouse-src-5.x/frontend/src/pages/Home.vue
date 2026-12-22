<script setup>
import { watch, ref, computed } from "vue"
import { get } from "../api.js"
import { state, go, inventory, needLogin, uiGet, uiSet } from "../state.js"
import { number, stamp, openBom, createBom, actionsCount, localTime } from "../flows.js"
import { openMarket } from "../market.js"
import Shelf from "../components/Shelf.vue"
import Chip from "../components/Chip.vue"

const d = ref(null)
const projects = ref(null)
const error = ref("")
const projectError = ref("")
const mode = ref(uiGet("shelf_home", ""))
const colors = ["var(--signal)", "#49af9d", "#d8a052", "#7594d0", "#a7b2bc"]
const views = {
  all: { label: "全部库存", total: d => d.stats.kinds+(state.inbox?.sharedCount||0), open: () => {state.stockScope="both";inventory()} },
  low: { label: "待补货", total: d => d.low_count, open: () => go("lowstock") },
  uncat: { label: "待归类", total: d => d.stats.uncat, open: () => go("browse", { sub: "未分类", targetKey: null }) },
  held: { label: "项目预留", total: d => number(d.stats.held) + " 件", open: () => go("boms") },
}

// BOM 计算耗时或失败都不影响首页读库存。
function observe(path, target, failure, transform = value => value) {
  const retry = ref(0)
  watch([() => state.dataVersion, () => path==="/api/dashboard" && state.cartVersion, retry], async (_, old, cleanup) => {
    let current = true
    cleanup(() => { current = false })
    failure.value = ""
    try {
      const result = await get(path, null, { quiet: true })
      if (current) target.value = transform(result)
    } catch (e) {
      if (current) failure.value = e.message
    }
  }, { immediate: true })
  return () => retry.value++
}
const load = observe("/api/dashboard", d, error, stats => {
  if (!Object.hasOwn(views, mode.value)) {
    mode.value = stats.low_count ? "low" : stats.stats.uncat ? "uncat" : "all"
  }
  return stats
})
const loadProjects = observe("/api/projects/summary", projects, projectError, p => p.items.slice(0, 3))
const bands = computed(() => {
  const items = d.value.distribution
  const top = items.slice(0, 4)
  if (items.length > 4) {
    const qty = items.slice(4).reduce((sum, x) => sum + x.qty, 0)
    top.push({ key: "", name: "另 " + (items.length - 4) + " 类", qty })
  }
  return top
})
const free = computed(() => Math.max(0, d.value.stats.qty - d.value.stats.held))
const warehouse = computed(() => {
  if (state.user?.primary) return "我的原仓库"
  if (state.user) return state.user.display + (state.user.remote ? " 的个人仓库" : " 的本机仓库")
  return state.device?.server ? "本机仓库" : "本地游客仓库"
})
const site = computed(() => {
  const u = state.user
  if (!u) return state.device?.server ? "游客 · 未登录" : "未登录"
  if (!u.remote) return "仅本机 · @" + u.handle
  return [u.primary ? "站主" : "共享站", u.offline ? "离线访问" : "", u.server].filter(Boolean).join(" · ")
})
const signed = n => n > 0 ? "+" + number(n) : number(n)
const kitProgress = b => b.remaining ? 100*(b.count-b.missing)/Math.max(1,b.count) : 100*b.kits/Math.max(1,b.copies)
function select(name) {
  mode.value = name
  uiSet("shelf_home", name)
}

const unread = computed(() => state.inbox?.loans?.filter(l => l.unread).length || 0)
const action = computed(actionsCount)
const tagline = computed(() => {
  if (!state.user) {
    const cloud = state.device?.cloud
    if (cloud?.enabled) {
      if (cloud.offline) return "私有云暂时离线"
      return cloud.count == null ? "已开启私有同步" : "私有云已同步 " + number(cloud.count) + " 种物料"
    }
    return state.device?.setup ? "电脑关机后，好友仍可按权限领用。" : "按好友设置查库存和领用权限。"
  }
  if (!state.user.remote && !action.value) return "仅本机账号。跨电脑共享请先连接同一共享站。"
  if (unread.value) return "好友已领用 · " + unread.value + " 条新记录"
  if (state.inbox?.offline || state.user.offline) return "当前离线，可查看获准的副本。"
  if (action.value) return action.value + " 项待处理"
  if (state.inbox?.catalog?.stamp) return "库存同步于 " + localTime(state.inbox.catalog.stamp)
  return "普通库存未共享"
})
const cta = computed(() => {
  if (!state.user) return state.device?.setup ? "开通站主账号" : "登录 / 注册"
  if (!state.user.remote && !action.value) return "连接共享站"
  if (unread.value) return "查看领用"
  return action.value ? "查看待办" : "找物料"
})
function social() {
  if (!state.user) return needLogin()
  if (!state.user.remote && !action.value) return needLogin("friends",true)
  let tab = "find"
  if (unread.value) tab = "loans"
  else if (state.inbox?.friends?.some(f => f.state === "pending" && f.created_by !== state.user.id)) tab = "contacts"
  else if (state.inbox?.pending?.length) tab = "mine"
  else if (action.value) tab = "loans"
  go("friends", { friendsTab: tab, friendsQuery: "", friendSource: "", borrowItem: null, borrowBinding:null })
}
</script>
<template>
 <section class="home52">
  <div v-if="error" class="notice bad" role="alert">{{error}} <button class="link" @click="load">重试</button></div>
  <template v-else-if="d">
   <div class="bench-grid">
    <div class="sum-section">
     <div class="bench-title">
      <div class="bench-identity">
       <button type="button" class="warehouse-name" title="查看账号与切换仓库" @click="needLogin('home')">
        <i></i><b>{{warehouse}}</b><span>{{site}}</span><svg class="ic ic-sm" aria-hidden="true"><use href="#i-chevron-down"/></svg>
       </button>
       <div class="stock-summary metrics">
        <button @click="state.stockScope='mine';inventory()"><strong>{{number(d.stats.kinds)}}</strong> 条库存</button>
        <span class="sum-slash">/</span>
        <button @click="state.stockScope='mine';inventory()"><strong>{{number(d.stats.qty)}}</strong> 件在库</button>
        <button v-if="state.inbox?.sharedCount" class="stock-free shared-total" @click="state.stockScope='friends';inventory()"><svg class="ic"><use href="#i-people"/></svg> 好友 {{number(state.inbox.sharedCount)}} 条</button>
        <button v-if="d.stats.held" class="stock-free" @click="select('held')">可用 <b>{{number(free)}}</b> 件</button>
       </div>
      </div>
      <div class="actions"><button class="btn" @click="go('outbound')"><svg class="ic"><use href="#i-box-out"/></svg>核料出库</button>
       <button class="btn btn-blue" @click="go('intake')"><svg class="ic"><use href="#i-plus"/></svg>入库</button></div>
     </div>
     <div v-if="d.stats.qty" class="stock-band">
      <div class="ribbon" aria-label="各分类在库件数">
       <button v-for="(b,i) in bands" :key="b.key" :style="{background:colors[i],flexGrow:b.qty}" :aria-label="b.name+' '+b.qty+' 件'" :title="b.name+' · '+number(b.qty)+' 件'" @click="inventory(b.key)"></button>
      </div>
      <div class="legend"><button v-for="(b,i) in bands" :key="b.key" @click="inventory(b.key)" :title="b.key ? b.name : '查看全部分类'"><i :style="{background:colors[i]}"></i>{{b.name.split(' / ')[0]}} <b>{{number(b.qty)}}</b></button></div>
     </div>
     <div v-else-if="d.stats.uncat" class="first-steps"><button class="link" @click="inventory('uncat')">整理 {{d.stats.uncat}} 条待归类元件 →</button></div>
     <div v-else class="first-steps">
      <template v-if="state.user&&!state.user.primary">
       <span>当前账号暂无库存。退出后回到游客仓库，选「仅本机」可登录旧账号。</span>
       <button class="link" @click="needLogin('home')">切换仓库</button>
       <button class="link" @click="state.settingsTab='data';state.settingsOpen=true">预览迁移 →</button>
      </template>
      <template v-else>
       <span>当前为本机原仓库。以前用账号存过料？</span>
       <button class="link" @click="needLogin('home')">{{state.user?"切换账号":"登录原账号"}}</button>
       <button class="link" @click="state.settingsTab='data';state.settingsOpen=true">导入库存包 →</button>
      </template>
     </div>
    </div>
    <button class="friend-poster" :class="{unread}" @click="social">
     <span><b>好友共享</b><small>{{tagline}}</small><span class="poster-cta">{{cta}} <span>↗</span></span></span>
     <Chip/>
    </button>
    <div class="stock-queue">
     <div class="queue-tabs" role="group" aria-label="库存视图">
      <button v-for="(view,name) in views" :key="name" :aria-pressed="mode===name" :class="{picked:mode===name}" @click="select(name)">{{view.label}} <em>{{view.total(d)}}</em></button>
      <button class="queue-more" :title="'展开' + views[mode].label" @click="views[mode].open">展开 <span>↗</span></button>
     </div>
     <Shelf short :size="8" :kind="mode"/>
    </div>
    <aside class="bench-agenda">
     <section>
      <div class="agenda-head"><h2>项目备料</h2><button class="link" @click="go('boms')">全部项目 →</button></div>
      <div v-if="projectError" role="alert" class="notice bad">{{projectError}} <button class="link" @click="loadProjects">重试</button></div>
      <p v-else-if="!projects" class="hint">正在核对项目用量…</p>
      <button v-else class="kit-line" :aria-label="(b.remaining?'待补领 · ':'')+b.name" v-for="b of projects" :key="b.remaining || b.id" @click="openBom(b)">
       <span><b>{{b.remaining?'待补领 · ':''}}{{b.name}}</b><small :class="{warn:b.missing,good:b.missing===0}">{{b.excelConflictCount?'核对表格':b.missing===null?'待核对':b.missing?'缺 '+number(b.shortage)+' 件':'已齐料'}}</small></span>
       <template v-if="b.missing !== null">
        <span class="kit-meter" aria-hidden="true"><i :style="{width:kitProgress(b)+'%'}"></i></span>
        <span><small v-if="b.remaining">批次 {{b.batchId.slice(-6)}}</small><small v-else>{{b.held?"已预留 · ":""}}可做 <b>{{b.kits}} / {{b.copies}}</b> 套</small><small>齐料 {{b.count - b.missing}} / {{b.count}} 行</small></span>
       </template>
      </button>
      <button class="kit-empty" v-if="!projectError && projects && !projects.length" @click="createBom"><svg class="ic"><use href="#i-plus"/></svg><span>新建项目<small>导入 BOM，按套数核对用量</small></span></button>
     </section>
     <button class="studio-line" @click="go('purchase')">
      <svg class="ic"><use href="#i-cart"/></svg><span><b>PartsStudio 采购</b><small>{{state.cart.length?state.cart.length+' 行待采购':'配单、核价与收货'}}</small></span><span>→</span>
     </button>
     <div class="home-links">
       <button @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg>{{state.marketCount?state.marketCount+' 张相关券':'立创领券'}}</button>
       <button @click="go('assistant')"><svg class="ic"><use href="#i-spark"/></svg>问 Codex 怎么买</button>
     </div>
     <section class="recent-log">
      <div class="agenda-head"><h2>最近出入库</h2><button class="link" @click="go('ledger')">账本 →</button></div>
      <button v-for="r of d.recent.slice(0,5)" :key="r.id" @click="state.recentOpen=true" :title="r.reason||r.action">
       <span class="move-arrow" :class="{in:r.total_delta>0}">{{r.total_delta>0?'↙':r.total_delta<0?'↗':'·'}}</span>
       <span><b>{{r.reason||r.action}}</b><small>{{stamp(r.time).slice(5)}} · {{r.status==='正常'?r.action:r.status}}</small></span>
       <strong class="numeric" :class="{good:r.total_delta>0}">{{signed(r.total_delta)}}</strong>
      </button>
      <p v-if="!d.recent.length">首次入库后，在这里查看最近变动。</p>
     </section>
    </aside>
   </div>
  </template>
  <p v-else class="blank" role="status">正在读取本机仓库…</p>
 </section>
</template>
<style scoped>
.bench-identity { min-width: 0; max-width: 100%; }
.warehouse-name { flex-wrap: wrap; text-align: left; max-width: 100%; }
.warehouse-name b { color: var(--text); font-weight: 600; }
.warehouse-name:hover b { color: var(--ink); text-decoration: underline; }
.warehouse-name span { overflow-wrap: anywhere; }
</style>
