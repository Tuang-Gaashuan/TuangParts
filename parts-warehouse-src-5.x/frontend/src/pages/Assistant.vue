<script setup>
import {computed,ref,onDeactivated,watch} from "vue"
import { useActiveLoad } from "../composables/useActiveLoad.js"
import {state,go,findFriend,ask,toast} from "../state.js"
import {DESKTOP,post,get} from "../api.js"
import {loadCart,flushCart,appendCart,number,partText,openBom} from "../flows.js"
import {native,openMarket,startStudio} from "../market.js"
import {issueText,openRestock} from "../components/stock.js"
import CliReviewPanel from "../features/assistant/CliReviewPanel.vue"
import Modal from "../components/Modal.vue"
const d=ref(null),loadErr=ref(""),running=ref(false),source=ref("bom"),selected=ref(),finding=ref(false),hits=ref(null),lookupErr=ref("")
const link=ref(),error=ref(""),tested=ref(null),checking=ref(false),editing=ref(false),locations=ref(true),friends=ref(false),page=ref(1)
const limit=12
const localOnly=computed(()=>!state.user||state.user.primary)
const ready=computed(()=>link.value?.allowed&&link.value?.configured&&link.value?.installed)
const opts=[["bom","项目缺口"],["cart","已列采购"],["low","补货建议"]]
const batch=ref(""), preparing=ref(null), friendError=ref("")
const batches=computed(()=>Array.from(new Map((d.value?.needs.items||[]).filter(x=>x.source==="bom")
 .map(x=>[x.batchId,x])).values()))
const rows=computed(()=>d.value?.needs.items.filter(x=>x.source===source.value&&
  (source.value!=="bom"||!batch.value||x.batchId===batch.value))||[])
const visibleRows=computed(()=>rows.value.slice((page.value-1)*limit,page.value*limit))
const showBatch=(i,r)=>source.value==="bom"&&(i===0||visibleRows.value[i-1].batchId!==r.batchId)
const stale=computed(()=>running.value||!!loadErr.value||state.cartConflict)
const offers=computed(()=>d.value?.coupons.filter(c=>c.eligible&&(c.relevant||c.mark==="held"))||[])
const prompts={buy:"用 tuangparts 的 procurement_brief 和 workflow_plan 查我本机仓库（会复用 24h 已缓存的实时报价）。常规阻容/分立平替与算券已由本地 0-Token 引擎算好，请你重点帮我分析：被锁死的整盘/缺货/缺码项怎么找替代、哪些券有立创 9 折掉券风险、哪些凑单囤太多不划算。公开试算券不要当成已领，未核实的替代料不要自动选，只读不下单。",stock:"用 tuangparts 的 inventory_summary、purchase_needs 帮我盘点本机库存，区分可用、预留和缺货，列出需要核对的物料。",coupons:"用 tuangparts 的 coupon_opportunities 和 check_checkout 看已领券、匹配需求的公开券和凑单机会。比较折后金额和失券风险。不要把公开券当成已领，不自动领券或买料。"}
const kind=ref("buy")
const configText=computed(()=>link.value?JSON.stringify({mcpServers:{tuangparts:{command:link.value.command[0],args:link.value.command.slice(1)}}},null,2):"")
const inCart=r=>r.source!=="cart"&&r.listedQty>=r.qty
let seq = 0, friendSeq = 0
const load = useActiveLoad([
  () => state.dataVersion, () => state.cartVersion, () => state.couponVersion,
], async (_, previous, current) => {
  friendSeq++
  preparing.value = null
  friendError.value = ""
  running.value = true
  loadErr.value = ""
  try {
    if (!await loadCart() || !current() || !await flushCart()) {
      if (current()) loadErr.value = "采购清单暂不可用，请重新读取。"
      return false
    }
    if (!current()) return false
    const result = await post("/api/market/read", {refresh:"cache",brief:true}, {quiet:true})
    if (!current()) return false
    if (!d.value) source.value = opts.find(([v]) => result.needs.counts[v])?.[0] || "bom"
    d.value = result
    if (!batches.value.some(x => x.batchId === batch.value)) batch.value = ""
    page.value = Math.min(page.value, Math.max(1, Math.ceil(rows.value.length / limit)))
  } catch (e) {
    if (current()) loadErr.value = e.message
    return false
  } finally {
    if (current()) running.value = false
  }
})
// 只绑定刚重新核对过的同一批原行。补领已是总余量，不得回退到完整项目。
async function findForRow(r){
 if(stale.value||preparing.value)return
 if(!state.user||r.source!=="bom"||!r.batchId||!Number.isInteger(r.rootIndex)||(!r.projectId&&!r.remaining)){
   return findFriend(r,r.source==="low"?r.unlistedQty:r.qty)
 }
 const id=++friendSeq
 preparing.value=r;friendError.value=""
 try{
   let request
   if(r.remaining){
     const {remaining}=await get("/api/boms",null,{quiet:true})
     const task=remaining[r.remaining]
     if(!task)throw new Error("此补领任务已处理，请重新盘点")
     request={id:"",remaining:r.remaining,copies:1,name:task.name,items:task.items}
   }else{
     const {item,hold}=await get("/api/boms/get",{id:r.projectId},{quiet:true})
     request={id:item.id,name:item.name,revision:item.revision,items:hold?.items||item.items,copies:hold?.copies||item.copies}
   }
   if(id!==friendSeq)return
   const plan=await post("/api/boms/plan",request,{quiet:true})
   if(id!==friendSeq||state.page!=="assistant")return
   const rowIndex=plan.rootIndices.indexOf(r.rootIndex), row=plan.results[rowIndex]
   if(!row||plan.batchId!==r.batchId||plan.projectId!==r.projectId||row.missing!==r.qty||
     ["name","brand","package","spec"].some(k=>String(row.item[k]??"").trim()!==r[k])||
     (row.supplierCode||"")!==(r.code||""))throw new Error("物料或缺口已变更，请重新盘点")
   findFriend(row.item,row.missing,{...request,rowIndex,digest:plan.digest})
 }catch(e){if(id===friendSeq)friendError.value=e.message}
 finally{if(id===friendSeq)preparing.value=null}
}
useActiveLoad([localOnly], async (_, previous, current) => {
  error.value = ""
  try {
    const result = await native("status", {}, {quiet:true})
    if (!current()) return false
    link.value = result.link
    locations.value = link.value.locations
    friends.value = link.value.friends
  } catch (e) {
    if (current()) error.value = e.message
    return false
  }
}, { enabled: () => DESKTOP && localOnly.value && !editing.value })
async function configure(enabled){
 if(checking.value)return
 if(enabled&&!await ask("允许外部 AI 客户端在你调用工具时读取本机原仓库、物料参数、BOM 缺口和采购信息？\n"+(locations.value?"允许查询具体库位。":"隐藏库位。")+(friends.value?"允许在线查询站主当前可见的好友物料。":"不查询好友库存。")+"\n本机接口不会修改库存或下单。使用时，查询结果会进入你所选的 AI 对话。",{okText:"启用授权"}))return
 checking.value=true;error.value="";tested.value=null
 try{
  link.value=(await native("configure",{enabled,locations:locations.value,friends:friends.value},{quiet:true})).link
  editing.value=false
  if(enabled)await testLink()
  else toast("已停止授权。已有连接再次查询时会被拒绝。")
 }catch(e){error.value=e.message}
 finally{checking.value=false}
}
async function testLink(){
 checking.value=true;error.value="";tested.value=null
 try{tested.value=await native("test",{},{quiet:true})}
 catch(e){error.value=e.message}
 finally{checking.value=false}
}
async function copy(){
 const text=prompts[kind.value]
 try{await navigator.clipboard.writeText(text)}
 catch{
  const el=document.createElement("textarea");el.value=text;document.body.append(el);el.select()
  const copied=document.execCommand("copy");el.remove()
  if(!copied)return toast("复制失败，请选中问题文字手动复制","error")
 }
 toast("已复制问题，未复制库存数据")
}
async function askCodex(){
 if(!ready.value)return
 try{await native("ask",{kind:kind.value});toast("已请求打开 Codex。确认问题后发送即可。")}
 catch{}
}
watch([source,batch],()=>page.value=1)
watch([source,batch,page],()=>{friendSeq++;preparing.value=null;friendError.value=""})
onDeactivated(()=>{closeLookup();friendSeq++;preparing.value=null})
function closeLookup(){seq++;selected.value=null;finding.value=false}
async function lookup(r){
 const k=++seq
 selected.value=r;finding.value=true;hits.value=null;lookupErr.value=""
 try{
  const a=await post("/api/studio/match",{q:r.code||r.name,need:r},{quiet:true})
  if(k===seq)hits.value=a.parts.filter(p=>p.fit.rank!==2).slice(0,10)
 }catch(e){if(k===seq)lookupErr.value=e.message}
 finally{if(k===seq)finding.value=false}
}
async function choose(p){
 const r=selected.value
 if(!r||inCart(r)||r.source==="cart")return
 if(!await ask("使用 "+p.code+" · "+p.model+"？\n"+p.brand+" · "+p.package+" · "+p.fit.note+"\n需求 "+r.qty+" 件，预计实购 "+p.fit.planned+" 件。请核对品牌、规格和用途。",{okText:"核对无误"}))return
 await appendCart([{...r,qty:r.targetQty??r.qty,original:r,code:p.code,brand:p.brand,package:p.package||r.package}],r.label)
 selected.value=null
}
</script>
<template>
<section class="assistant-page">
 <div class="page-title">
  <div><h1>备料助手</h1><p>盘点库存与缺口，选用本机 CLI 或内置 AI 接口输出结构化复核卡片，核验后一键回填采购清单。</p></div>
  <div class="actions"><button class="btn" @click="load" :disabled="running"><svg class="ic"><use href="#i-refresh"/></svg>{{running?"正在核料":"重新盘点"}}</button><button class="btn btn-blue" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg>按券试算</button></div>
 </div>
 <div class="notice" role="alert" v-if="loadErr||state.cartConflict||friendError">{{loadErr||friendError||"采购清单在其他窗口更新，请先重新读取。"}} {{loadErr&&d?"当前显示上次盘点。":""}}
   <button v-if="state.cartConflict" class="link" @click="go('purchase')">查看采购清单</button>
   <button v-else class="link" :disabled="running" @click="load">重新读取</button>
 </div>
 <div class="market-layout">
  <div v-if="d" class="needs-body" :aria-busy="running">
   <div class="count-line"><span><b>{{number(d.summary.available)}}</b> 件可用</span><span>{{number(d.summary.reserved)}} 件已预留</span><span>{{number(d.summary.unclassified)}} 条待归类</span></div>
   <div class="market-tabs"><button v-for="[v,t] in opts" :key="v" :aria-pressed="source===v" @click="source=v">{{t}} <em>{{d.needs.counts[v]||0}}</em></button></div>
   <div class="need-filter">
     <p class="deal-caption">{{source==="low"?"电子元件和常备料，含已列齐项。芯片下限 2 件，其他 10 件，常备按自定下限。领空或重叠的物料请单独核对。":source==="bom"?"每批独立核算，已列采购在到货前仍算缺料。":"确认 C 编码后，可按起购量和已领券试算。"}}</p>
     <select v-if="source==='bom'&&batches.length>1" v-model="batch" aria-label="筛选备料批次">
       <option value="">全部批次 · {{batches.length}}</option>
       <option v-for="r in batches" :key="r.batchId" :value="r.batchId">{{r.label}} · {{r.batchId.slice(-6)}}</option>
     </select>
   </div>
   <div class="notice" v-if="source==='bom'&&d.needs.errors.length">核料未完成 · {{d.needs.errors.join("、")}} <button class="link" @click="go('boms')">核对项目</button></div>
   <template v-for="(r,i) of visibleRows" :key="source+'-'+page+'-'+(r.batchId||r.lowKey||'')+'-'+(r.rootIndex??i)">
   <div v-if="showBatch(i,r)" class="need-batch">
     <b :title="r.label">{{r.label}}</b>
     <small class="batch-ref" :title="r.batchId">批次 {{r.batchId.slice(-6)}}</small>
     <span v-if="r.held" class="tag green">已预留</span>
     <button class="link" @click="openBom(r)">{{r.remaining?'继续补领':'打开核料'}}</button>
   </div>
   <div class="need-row">
    <div><b :title="r.name">{{r.name||r.code||"未填写"}}</b><small :title="partText(r)">{{[r.package,r.brand,r.code,r.spec].filter(Boolean).join(" · ")||r.label}}</small>
      <small v-if="source==='bom'">本机可配 {{number(r.allocated)}} / {{number(r.required)}} 件 <span v-if="r.friendQty" class="good"> · 好友实领 {{r.friendQty}} 件</span></small>
      <small v-if="source==='low'&&r.issueCount" :title="'最近领用 '+r.lastIssued">{{r.depleted?"已领空 · ":r.frequent?"常用 · ":""}}{{issueText(r)}}</small>
      <small v-if="r.reviewReason||r.creditWarning" class="warn">{{r.reviewReason||r.creditWarning}}</small>
      <button v-if="r.alternatives?.length" class="local-alt" :disabled="stale" @click="openBom(r,undefined,true)">
        <span><svg class="ic"><use href="#i-box-in"/></svg>核对本库替代料 · 尚未抵扣缺口 →</span>
        <span v-for="(x,j) in r.alternatives" :key="j">{{[x.name,x.package,x.brand,x.code].filter(Boolean).join(' · ')}}，可用 {{number(x.available)}} 件<br>{{x.basis}} · {{x.reason}}</span>
      </button>
    </div>
    <div class="need-qty"><b class="numeric" :class="{warn:source==='bom'}">{{source==="bom"?"缺 ":source==="low"?"缺 ":""}}{{r.qty>0?number(r.qty)+' 件':'待核对'}}</b>
      <small v-if="source==='low'">可用 {{number(r.available)}} · 预留 {{number(r.held)}} · 下限 {{number(r.threshold)}}</small>
      <small v-if="source==='cart'">{{r.linkedQty?'已关联 '+number(r.linkedQty)+' 件':'未关联项目或补货'}}</small>
      <small v-else-if="r.listedQty" :class="{good:inCart(r)}">已列 {{number(r.listedQty)}} · {{r.listedQty>r.qty?"多列 "+number(r.listedQty-r.qty):r.unlistedQty?"还需列 "+number(r.unlistedQty):"已列齐"}}</small>
    </div>
    <div class="need-act"><button class="link" :disabled="!r.qty||stale||!!preparing||(source==='low'&&!r.unlistedQty)" @click="findForRow(r)">{{preparing===r?"核对中":"找好友"}}</button>
    <button class="btn btn-sm" v-if="source==='cart'||inCart(r)" @click="go('purchase')">{{source==="cart"?"去配单":"查看清单"}}</button>
    <button class="btn btn-sm" v-else-if="source==='low'&&r.review" @click="openRestock(r)">核对补货</button>
    <button class="btn btn-sm" v-else :disabled="!r.qty||stale" @click="lookup(r)">{{r.listedQty?"更新需求":"找料号"}}</button></div>
   </div>
   </template>
   <div class="market-empty" v-if="!rows.length&&!(source==='bom'&&d.needs.errors.length)"><b>{{source==="bom"?"没有待补的项目行":source==="low"?"暂无低库存":"暂未列入采购"}}</b><button class="link" @click="go(source==='bom'?'boms':source==='low'?'lowstock':'purchase')">查看明细 →</button></div>
   <div v-if="rows.length>limit" class="actions deal-nav"><small>第 {{page}} / {{Math.ceil(rows.length/limit)}} 页</small><button class="btn btn-sm" :disabled="page===1" @click="page--">上一页</button><button class="btn btn-sm" :disabled="page*limit>=rows.length" @click="page++">下一页</button></div>
   <button v-if="offers.length" class="coupon-shortcut" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg><span><b>{{d.stale?"活动需更新":offers.length+" 张相关券"}}</b> · {{[...new Set(offers.map(c=>c.brand))].slice(0,3).join("、")}}</span><span>→</span></button>
  </div>
  <p v-else-if="!loadErr">正在读取已保存的库存和项目…</p>
  <aside class="coach-panel">
   <CliReviewPanel :has-cart="!!(state.cart.length || d?.needs?.counts?.cart)"/>
   <details class="legacy-mcp">
    <summary>外部 MCP 接入（可选）</summary>
    <p v-if="!localOnly" class="hint">此账号使用独立仓库。本机 MCP 只接原仓库，请切回原仓库后使用。</p>
    <template v-else>
     <label class="coach-selector">预设提问<select v-model="kind" aria-label="选择要问的问题"><option value="buy">现在怎么买料</option><option value="stock">本地还有什么</option><option value="coupons">用哪些券合适</option></select></label>
     <p class="assistant-prompt">{{prompts[kind]}}</p>
     <div class="actions"><button v-if="ready" class="btn btn-sm" @click="askCodex">在 Codex 打开 <svg class="ic ic-sm"><use href="#i-external"/></svg></button><button class="link" @click="copy">复制问题</button></div>
     <div v-if="!DESKTOP" class="hint">请在 Windows 版 TuangParts 中管理本机接口。</div>
     <template v-else>
      <div class="agenda-head"><h2>本机只读 MCP 接口</h2><button class="link" v-if="ready" @click="editing=!editing">{{editing?"收起":"权限"}}</button></div>
      <p class="hint">支持 Codex / Claude / Cursor 等客户端读取本机库存、项目、报价与券，不会领券、下单或写库存。</p>
      <p class="warn" v-if="link?.conflict">同名接口已指向另一个程序，已保留原配置。</p>
      <div v-if="link&&(!ready||editing)" class="scope-options">
        <label><input v-model="locations" type="checkbox">允许查询库位</label>
        <label><input v-model="friends" type="checkbox">允许在线查已授权的好友库存</label>
        <small v-if="friends">须站主保持登录。只读取服务当前允许的字段。</small>
        <button class="btn btn-blue" :disabled="checking||link.conflict||!link.installed" @click="configure(true)">{{ready?"保存权限":"启用只读授权"}}</button>
        <button class="link" v-if="link.allowed" @click="configure(false)">停用查询授权</button>
      </div>
      <button v-if="ready" class="link" :disabled="checking" @click="testLink">{{checking?"核对中…":"检测接口并盘点"}}</button>
      <p v-if="tested" class="good" role="status">{{tested.tools}} 个工具可用 · {{tested.summary.kinds}} 条库存 · {{number(tested.summary.quantity)}} 件</p>
      <details v-if="link"><summary>其他 MCP 客户端</summary><p class="hint">使用标准输入输出启动本机程序。停用授权会同时阻止其他客户端查询。</p><pre>{{configText}}</pre></details>
      <p class="bad" v-if="error">{{error}}</p>
     </template>
    </template>
   </details>
  </aside>
 </div>
 <Modal v-if="selected" wide @close="closeLookup">
  <h3>{{selected.name}} · 需求 {{selected.qty}} 件</h3><p class="hint">{{partText(selected)}}</p>
  <p v-if="finding">正在查询本机 PartsStudio…</p>
  <p v-if="lookupErr" class="notice">{{lookupErr}} <button v-if="DESKTOP" class="link" @click="async()=>{const r=selected;if(await startStudio()&&selected===r)lookup(r)}">启动工作台并重试</button><button v-else class="link" @click="lookup(selected)">重试</button></p>
  <p v-else-if="hits&&!hits.length" class="hint">当前商品库内未找到符合主要参数的候选，可先保留需求再手动匹配。</p>
  <div v-for="part of hits||[]" :key="part.code" class="compare-row">
   <div><b>{{part.code}} · {{part.model}}</b><small>{{part.brand}} · {{part.package}} · {{part.name}}</small><small :class="{warn:part.fit.rank}">{{part.fit.note}}</small></div>
   <div>起购 {{part.minBuy}}<small>预计实购 {{part.fit.planned}}</small></div>
   <button class="btn btn-sm" @click="choose(part)">选用</button>
  </div>
  <div class="modal-actions"><button class="btn" @click="closeLookup">取消</button><button class="btn btn-blue" @click="async()=>{await appendCart([{...selected,qty:selected.targetQty??selected.qty}],selected.label);closeLookup()}">仅加入需求</button></div>
 </Modal>
</section>
</template>
<style scoped>
.legacy-mcp { margin-top: 14px; padding-top: 10px; border-top: var(--bd); font-size: var(--fs-xs); }
.legacy-mcp > summary { cursor: pointer; color: var(--text-2); font-weight: 500; }
.legacy-mcp[open] > summary { margin-bottom: 8px; }
</style>
