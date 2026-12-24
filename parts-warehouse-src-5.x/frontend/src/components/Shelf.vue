<script setup>
import { ref, watch, computed, nextTick, onDeactivated } from "vue"
import { state, go, locate, findFriend, inventory, openShared } from "../state.js"
import { get } from "../api.js"
import { useActiveLoad } from "../composables/useActiveLoad.js"
import Modal from "./Modal.vue"
import { number, appendCart } from "../flows.js"
import { available, needed, shareStock, issueText, openRestock } from "./stock.js"

const props = defineProps({
  kind: { type: String, default: "all" },
  scope: { type: String, default: "both" },
  group: { type: String, default: "" },
  sub: { type: String, default: "" },
  query: { type: String, default: "" },
  size: { type: Number, default: 20 },
  short: Boolean,
  paused: Boolean,
})
defineEmits(["clear"])
const page = ref(null)
const offset = ref(0)
const error = ref("")
const busy = ref(false)
const buying = ref(false)
const sort = ref("")
const desc = ref(false)
const peek = ref(null)
const root = ref(null)
const rows = computed(() => page.value?.items || [])
const total = computed(() => page.value?.total || 0)
const shortage = computed(() => ["low", "pinned"].includes(props.kind))
const bins = it => it.bins?.length ? it.bins.join("、") : it.location
const byBin = computed(() => sort.value === "location" || (sort.value !== "spec" && rows.value.some(it => bins(it))))
const headers = computed(() => [
  ["name", "型号 / 分类"], ["package", "封装"],
  byBin.value ? ["location", page.value?.shared ? "库位 / 来源" : "库位"] : ["spec", "规格"],
  ["qty", shortage.value ? "可用 / 下限" : "在库 / 可用"],
])
const view = computed(() => [props.kind, props.group, props.sub, props.size, props.scope])
const revision = computed(()=>props.kind==="all" ? state.inbox?.sharedVersion : "")
const retry = ref(0)
let focusFirst = false

function order(key) {
  desc.value = sort.value === key ? !desc.value : key === "qty"
  sort.value = key
  offset.value = 0
}
function turn(direction) {
  if (busy.value) return
  focusFirst = true
  offset.value += props.size * direction
}
watch(view, () => { sort.value = ""; desc.value = false })
watch([view, () => props.query], () => {
  offset.value = 0
  page.value = null
  focusFirst = false
})
useActiveLoad([view, () => props.query, offset, sort, desc, () => state.dataVersion, retry, revision,
  () => shortage.value && state.cartVersion], async ([,q], old, current) => {
    if (old[7] !== revision.value && page.value?.shared) page.value=null
    busy.value = true
    error.value = ""
    try {
      const result = await get("/api/shelf", {
        kind: props.kind, group: props.group, sub: props.sub, size: props.size, scope: props.scope,
        q, offset: offset.value, sort: sort.value, desc: +desc.value,
      }, { quiet: true })
      if (!current()) return
      if (!result.items.length && offset.value) {
        offset.value = Math.max(0, Math.ceil(result.total / props.size) - 1) * props.size
        return
      }
      page.value = result
      if (focusFirst) {
        focusFirst = false
        nextTick(() => {
          if (!current()) return
          const element = root.value?.querySelector(".part-name")
          element?.focus({preventScroll:true})
          root.value?.scrollIntoView({block:"start"})
        })
      }
    } catch (e) {
      if (current()) error.value = e.message
      return false
    } finally {
      if (current()) busy.value = false
    }
  }, {
    enabled: () => !props.paused,
    delay: ([,q], old) => q && q !== old[1] ? 85 : 0,
  })

onDeactivated(() => { peek.value = null })
watch(() => peek.value && state.dataVersion, (_, previous) => {
  if (previous != null) peek.value = null
})
function open(it) {
  peek.value = null
  if (it.friend) return openShared(it)
  if (it.qty > 0 || it.sub === "未分类") locate(it)
  else if(it.lowKey) openRestock(it)
  else go("lowstock")
}
async function buy(it) {
  if (buying.value || busy.value) return
  if (it.lowKey) return openRestock(it)
  buying.value = true
  try {
    await appendCart([{ ...it, qty: needed(it) }], "工作台补料")
  } finally { buying.value = false }
}
function focusFirstRow() {
  if(!busy.value&&!error.value)root.value?.querySelector(".part-name")?.focus()
}
defineExpose({focusFirstRow})
function moveRow(event) {
  if (!["ArrowUp", "ArrowDown","Home","End"].includes(event.key)) return
  const row = event.target.closest("tr")
  const next = {ArrowUp:row.previousElementSibling,ArrowDown:row.nextElementSibling,Home:row.parentElement.firstElementChild,End:row.parentElement.lastElementChild}[event.key]
  if (!next) return
  event.preventDefault()
  next.querySelector(".part-name")?.focus()
}
</script>
<template>
 <div ref="root" class="shelf" :class="{mini:short}" :aria-busy="busy">
  <div class="shelf-status" v-if="!short && !error" role="status">
   <span v-if="busy&&page">正在更新库存…</span>
   <span v-else-if="page?.shared">共 <b>{{number(total)}}</b> 条<span v-if="scope!=='friends'"> · 我的 {{number(page.quantity)}} 件</span> · 好友可用 {{number(page.sharedQuantity)}} 件</span>
   <span v-else-if="page">共 <b>{{number(total)}}</b> 条 · {{number(page.quantity)}} 件</span>
   <span v-else>读取中…</span>
   <button v-if="query" class="link" @click="$emit('clear')">清除筛选</button>
   <small v-else-if="!page?.shared">图标看详情，型号定位原表</small>
  </div>
  <div v-if="error" class="notice bad" role="alert">{{error}} <button class="link" @click="retry++">重试</button></div>
  <div class="scroll-x" v-else-if="rows.length">
   <table class="shelf-table">
    <thead><tr>
     <th v-for="[k,label] in headers" :key="k" :aria-sort="sort!==k?'none':desc?'descending':'ascending'"><button @click="order(k)">{{label}} <span>{{sort===k?(desc?'↓':'↑'):'↕'}}</span></button></th>
     <th>操作</th>
    </tr></thead>
    <tbody :inert="busy" @keydown="moveRow">
     <tr v-for="(it,i) in rows" :key="it.sub+JSON.stringify(it.key)+(it.dup?':'+i:'')" :class="{'shared-row':it.friend}" @click="open(it)">
      <td><div class="part-title">
       <button class="part-mark" title="查看完整参数" :aria-label="'查看参数 '+it.name" @click.stop="it.friend?open(it):peek=it"><svg><use :href="it.group==='shared_other'?'#i-people':'#i-cat-'+it.group"/></svg></button>
       <div><button class="part-name" @click.stop="open(it)" :title="it.name">{{it.name||'未命名物料'}}</button>
        <small :title="[it.display,it.brand,it.sub,it.spec].filter(Boolean).join(' · ')"><span v-if="it.friend" class="shared-origin" :class="{'narrow-source':byBin}" :title="it.display+' @'+it.handle"><svg class="ic"><use href="#i-people"/></svg>{{it.display}}</span>{{[it.brand,it.sub,byBin&&it.spec].filter(Boolean).join(" · ")}}</small><small class="small-props">{{[it.package,it.location].filter(Boolean).join(" · ")}}</small></div>
      </div></td>
      <td :title="it.package">{{it.package||"—"}}</td>
      <td :title="it.friend?it.spec:byBin?bins(it):it.spec" @click.stop="it.friend?open(it):peek=it" class="params">
       <span v-if="it.friend && byBin" class="shared-origin" :title="it.display+' @'+it.handle"><svg class="ic"><use href="#i-people"/></svg>{{it.display}}</span>
       <span v-else-if="byBin" :class="{'bin-code':bins(it)}">{{bins(it)||"—"}}</span>
       <button v-else class="clip-spec" @click.stop="it.friend?open(it):peek=it">{{it.spec||"查看参数"}}</button>
      </td>
      <td v-if="it.friend" class="numeric"><b>{{number(it.available)}}</b><small v-if="it.offline">离线可查</small><small v-else>可用</small></td>
      <td v-else class="numeric">
       <b :class="{warn:shortage&&it.gap}">{{number(shortage?it.available:it.qty)}}</b>
       <span v-if="it.sub!=='未分类'"> / {{number(shortage?it.threshold:available(it))}}</span>
       <small v-if="it.held">已预留 {{number(it.held)}}</small>
       <small v-if="shortage && it.unlistedQty" class="stock-gap">{{it.depleted?"领空 · ":""}}待列 {{number(needed(it))}} 件</small>
       <small v-if="it.lowKey&&it.listedQty">{{it.unlistedQty?"已列":"已列齐"}} {{number(it.listedQty)}}</small>
      </td>
      <td @click.stop><div class="item-actions">
       <button v-if="it.friend" class="link" @click="open(it)">{{it.offline?'查看':'领用'}}</button>
       <button v-else-if="it.sub==='未分类'" class="link" @click="open(it)">去归类</button>
       <template v-else>
        <button v-if="shortage&&it.unlistedQty" class="link" @click="findFriend(it,it.unlistedQty)">找好友</button>
        <button v-else-if="!short&&!it.dup&&available(it)&&!(it.bins?.length>1)" class="link" @click="shareStock(it)">转入共享箱</button>
        <button v-else class="link" @click="open(it)">定位</button>
        <button v-if="shortage" class="link" @click="it.listedQty&&!it.unlistedQty?go('purchase'):openRestock(it)">{{it.unlistedQty?'核对补货':it.listedQty?'查看采购':'查看下限'}}</button>
        <button v-else class="iconbtn" :disabled="buying" title="加入采购清单" :aria-label="'加入采购 '+it.name" @click="buy(it)"><svg class="ic"><use href="#i-cart"/></svg></button>
       </template>
      </div></td>
     </tr>
    </tbody>
   </table>
  </div>
  <div v-else class="blank">
   <template v-if="busy">读取中…</template>
   <template v-else><b>{{query?'没有匹配结果':({low:'默认提醒中没有待补货的物料',held:'尚无项目预留',pinned:'尚未设置常备料',uncat:'物料已经全部归类'})[kind]||'这里暂时没有库存'}}</b>
    <p v-if="query">试试简化型号或清除筛选。</p>
    <button v-else-if="kind==='all'" class="link" @click="go('intake')">添加第一批元件 →</button>
    <button v-else-if="kind==='held'" class="link" @click="go('boms')">查看项目 →</button>
    <button v-else class="link" @click="inventory()">查看库存 →</button>
   </template>
  </div>
  <div v-if="!error && total>size" class="turns"><span>{{offset+1}}–{{Math.min(total,offset+size)}} / {{number(total)}}</span>
   <button class="iconbtn" :disabled="!offset||busy" @click="turn(-1)" aria-label="上一页">‹</button>
   <button class="iconbtn" :disabled="offset+size>=total||busy" @click="turn(1)" aria-label="下一页">›</button>
  </div>
  <Modal v-if="peek" @close="peek=null">
   <div class="row-title"><h3>物料详情</h3><button class="iconbtn" aria-label="关闭详情" @click="peek=null">×</button></div>
   <div class="peek"><div class="peek-name"><svg class="ic"><use :href="'#i-cat-'+peek.group"/></svg><b>{{peek.name}}</b></div>
    <dl><template v-for="[k,n] in [['brand','品牌'],['package','封装'],['spec','规格'],['sub','分类'],['location','库位'],['note','备注'],['source','来源']]">
     <dt v-if="k==='location'?bins(peek):peek[k]">{{n}}</dt><dd v-if="k==='location'?bins(peek):peek[k]">{{k==="location"?bins(peek):peek[k]}}</dd>
    </template></dl>
    <div class="peek-count"><span>在库 <b>{{number(peek.qty)}}</b></span><span>项目预留 <b>{{number(peek.held)}}</b></span><span>可用 <b>{{number(available(peek))}}</b></span></div>
    <p v-if="peek.lowKey" class="hint">{{peek.pinned?"常备":peek.family==="chip"?"芯片":"默认"}}下限 {{number(peek.threshold)}} 件 · 已列 {{number(peek.listedQty)}} 件 · 待列 {{number(peek.unlistedQty)}} 件</p>
    <p v-if="peek.issueCount" class="hint">{{issueText(peek)}} · 最近领用 {{peek.lastIssued}}</p>
   </div>
   <div class="modal-actions">
    <button v-if="peek.sub!=='未分类'&&needed(peek)" class="btn" @click="findFriend(peek,needed(peek));peek=null">找好友</button>
    <button v-if="peek.sub!=='未分类'&&(!peek.lowKey||peek.qty>0)" class="btn" @click="buy(peek);peek=null">{{peek.lowKey?'核对补货':'加入采购'}}</button>
    <button class="btn btn-blue" @click="open(peek)">{{peek.qty||peek.sub==='未分类'?'定位到原表':'去补货'}}</button>
   </div>
  </Modal>
 </div>
</template>
