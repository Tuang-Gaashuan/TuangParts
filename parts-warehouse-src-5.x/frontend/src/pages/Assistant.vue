<script setup>
import {computed,ref,onActivated,watch} from "vue"
import {state,go,findFriend,ask,toast} from "../state.js"
import {DESKTOP,post,get} from "../api.js"
import {loadCart,flushCart,appendCart,number,partText,openBom} from "../flows.js"
import {native,openMarket,shortMoney,startStudio} from "../market.js"
import Modal from "../components/Modal.vue"
const d=ref(null),loadErr=ref(""),running=ref(false),source=ref("bom"),selected=ref(),finding=ref(false),hits=ref(null),lookupErr=ref("")
const link=ref(),error=ref(""),tested=ref(null),checking=ref(false),editing=ref(false),locations=ref(true),friends=ref(false),page=ref(1)
const limit=12
const localOnly=computed(()=>!state.user||state.user.primary)
const ready=computed(()=>link.value?.allowed&&link.value?.configured&&link.value?.installed)
const opts=[["bom","项目缺口"],["cart","已列采购"],["low","补货建议"]]
const rows=computed(()=>d.value?.needs.items.filter(x=>x.source===source.value)||[])
const offers=computed(()=>d.value?.coupons.filter(c=>c.eligible&&(c.relevant||c.mark==="held"))||[])
const prompts={buy:"用 tuangparts 的 procurement_brief 查我的本地仓库，先核库存、项目缺口和已列采购，再按已领券、实际起购量、运费门槛、降价失券和历史报价建议怎么买料。未核实的替代料不要自动选。只读，不下单。",stock:"用 tuangparts 的 inventory_summary、purchase_needs 帮我盘点本机库存，区分可用、预留和缺货，列出需要核对的物料。",coupons:"用 tuangparts 的 coupon_opportunities 和 check_checkout 看已领券、匹配需求的公开券和凑单机会。比较折后金额和失券风险。不要把公开券当成已领，不自动领券或买料。"}
const kind=ref("buy")
const configText=computed(()=>link.value?JSON.stringify({mcpServers:{tuangparts:{command:link.value.command[0],args:link.value.command.slice(1)}}},null,2):"")
const inCart=r=>r.source!=="cart"&&state.cart.some(x=>r.code&&x.code===r.code||x.name===r.name&&x.package===r.package&&x.brand===r.brand)
let seq=0
async function load(){
 running.value=true;loadErr.value=""
 try{
  if(!await loadCart()||!await flushCart()){loadErr.value="采购清单暂不可用，请重新读取。";return}
  const r=await post("/api/market/read",{refresh:"cache",brief:true},{quiet:true})
  if(!d.value)source.value=opts.find(([v])=>r.needs.counts[v])?.[0]||"bom"
  d.value=r
  page.value=1
 }catch(e){loadErr.value=e.message}
 finally{running.value=false}
}
async function status(){
 if(!DESKTOP||!localOnly.value)return
 error.value=""
 try{
   link.value=(await native("status",{},{quiet:true})).link
   locations.value=link.value.locations;friends.value=link.value.friends
 }catch(e){error.value=e.message}
}
async function configure(enabled){
 if(checking.value)return
 if(enabled&&!await ask("允许 Codex 在你调用工具时读取本机原仓库、物料参数、BOM 缺口和采购信息？\n"+(locations.value?"允许查询具体库位。":"隐藏库位。")+(friends.value?"允许在线查询站主当前可见的好友物料。":"不查询好友库存。")+"\n本机接口不会修改库存或下单。使用时，查询结果会进入你所选的 AI 对话。",{okText:"允许并连接"}))return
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
watch(source,()=>page.value=1)
onActivated(()=>{load();status()})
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
 await appendCart([{...r,code:p.code,brand:p.brand,package:p.package||r.package}],r.label)
 selected.value=null
}
</script>
<template>
<section class="assistant-page">
 <div class="page-title">
  <div><h1>备料助手</h1><p>先查本机和好友的库存，再决定采购哪些元件。</p></div>
  <div class="actions"><button class="btn" @click="load" :disabled="running"><svg class="ic"><use href="#i-refresh"/></svg>{{running?"正在核料":"重新盘点"}}</button><button class="btn btn-blue" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg>按券试算</button></div>
 </div>
 <div class="notice" v-if="loadErr||state.cartConflict">{{loadErr||"采购清单在其他窗口更新，请先重新读取。"}} <button class="link" @click="go('purchase')">查看采购清单</button></div>
 <div class="market-layout">
  <div v-if="d" class="needs-body">
   <div class="count-line"><span><b>{{number(d.summary.available)}}</b> 件可用</span><span>{{number(d.summary.reserved)}} 件已预留</span><span>{{number(d.summary.unclassified)}} 条待归类</span></div>
   <div class="market-tabs"><button v-for="[v,t] in opts" :key="v" :aria-pressed="source===v" @click="source=v">{{t}} <em>{{d.needs.counts[v]||0}}</em></button></div>
   <p class="deal-caption">{{source==="low"?"按库存下限计算，项目和采购可能重复。工具、套装等可跳过。":source==="bom"?"各项目单独核算，已扣除其他项目预留。相似替代料需核对。":"已保存的采购需求。确认 C 编码后，可按起购量和已领券试算。"}}</p>
   <p class="warn" v-if="d.needs.errors.length">有 {{d.needs.errors.length}} 个项目未能核料，请在 BOM 页检查数量与规格。</p>
   <div v-for="(r,i) of rows.slice((page-1)*limit,page*limit)" :key="source+i" class="need-row">
    <div><b :title="r.name">{{r.name||r.code||"未填写"}}</b><small :title="partText(r)">{{[r.package,r.brand,r.code].filter(Boolean).join(" · ")||r.label}}</small>
      <button v-if="r.alternatives?.length" class="local-alt" @click="openBom({id:r.project})">
        <span><svg class="ic"><use href="#i-box-in"/></svg>本库有同封装候选 · 先核对 →</span>
        <span v-for="(x,j) in r.alternatives" :key="j">{{[x.name,x.package,x.brand].filter(Boolean).join(' · ')}}，剩 {{number(x.available)}} 件<br>{{x.reason}}，尚未抵扣缺口</span>
      </button>
    </div>
    <div class="need-qty"><b>{{r.qty>0?number(r.qty)+' 件':'待核对'}}</b><small>{{source==="low"?"在库 "+r.onHand:r.label}}</small></div>
    <div class="need-act"><button class="link" :disabled="!r.qty" @click="findFriend(r,r.qty)">找好友</button>
    <button class="btn btn-sm" v-if="source==='cart'||inCart(r)" @click="go('purchase')">{{source==="cart"?"去配单":"核对重复"}}</button>
    <button class="btn btn-sm" v-else :disabled="!r.qty" @click="lookup(r)">找料号</button></div>
   </div>
   <div class="market-empty" v-if="!rows.length"><b>{{source==="bom"?"没有待补的项目行":source==="low"?"暂无低库存":"暂未列入采购"}}</b><button class="link" @click="go(source==='bom'?'boms':source==='low'?'lowstock':'purchase')">查看明细 →</button></div>
   <div v-if="rows.length>limit" class="actions deal-nav"><small>第 {{page}} / {{Math.ceil(rows.length/limit)}} 页</small><button class="btn btn-sm" :disabled="page===1" @click="page--">上一页</button><button class="btn btn-sm" :disabled="page*limit>=rows.length" @click="page++">下一页</button></div>
   <button v-if="offers.length" class="coupon-shortcut" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg><span><b>{{d.stale?"活动需更新":offers.length+" 张相关券"}}</b> · {{[...new Set(offers.map(c=>c.brand))].slice(0,3).join("、")}}</span><span>→</span></button>
  </div>
  <p v-else-if="!loadErr">正在读取已保存的库存和项目…</p>
  <aside class="coach-panel">
   <div class="coach-heading"><svg class="ic"><use href="#i-spark"/></svg><h2>问 Codex</h2><span v-if="ready" class="good">已配置</span></div>
   <p v-if="!localOnly" class="hint">此账号使用独立仓库。Codex 只接原仓库，请切回原仓库后使用。</p>
   <template v-else>
    <label class="coach-selector">我想了解<select v-model="kind" aria-label="选择要问的问题"><option value="buy">现在怎么买料</option><option value="stock">本地还有什么</option><option value="coupons">用哪些券合适</option></select></label>
    <p class="assistant-prompt">{{prompts[kind]}}</p>
    <div class="actions"><button v-if="ready" class="btn btn-blue" @click="askCodex">在 Codex 打开 <svg class="ic ic-sm"><use href="#i-external"/></svg></button><button class="link" @click="copy">复制问题</button></div>
    <p class="deal-foot">只带入问题文字。你发送后，Codex 可查询授权的仓库数据。</p>
    <div v-if="!DESKTOP" class="hint">请在 Windows 版 TuangParts 中管理本机接口。</div>
    <template v-else>
     <div class="agenda-head"><h2>本机只读接口</h2><button class="link" v-if="ready" @click="editing=!editing">{{editing?"收起":"权限"}}</button></div>
     <p class="hint">读取本机库存、项目、报价与券。不会替你领券、下单或写入库存。</p>
     <p class="warn" v-if="link?.conflict">同名接口已指向另一个程序，已保留原配置。</p>
     <div v-if="link&&(!ready||editing)" class="scope-options">
       <label><input v-model="locations" type="checkbox">允许查询库位</label>
       <label><input v-model="friends" type="checkbox">允许在线查已授权的好友库存</label>
       <small v-if="friends">须站主保持登录。只读取服务当前允许的字段。</small>
       <button class="btn btn-blue" :disabled="checking||link.conflict||!link.installed" @click="configure(true)">{{ready?"保存权限":"连接 Codex"}}</button>
       <button class="link" v-if="link.allowed" @click="configure(false)">停用查询授权</button>
     </div>
     <button v-if="ready" class="link" :disabled="checking" @click="testLink">{{checking?"核对中…":"检测接口并盘点"}}</button>
     <p v-if="tested" class="good" role="status">{{tested.tools}} 个工具可用 · {{tested.summary.kinds}} 条库存 · {{number(tested.summary.quantity)}} 件</p>
     <p class="hint">首次连接后，如果当前对话找不到工具，请重新打开 Codex 再发起对话。</p>
     <details v-if="link"><summary>其他 MCP 客户端</summary><p class="hint">使用标准输入输出启动本机程序。停用授权会同时阻止其他客户端查询。</p><pre>{{configText}}</pre></details>
     <p class="bad" v-if="error">{{error}}</p>
    </template>
   </template>
  </aside>
 </div>
 <Modal v-if="selected" wide @close="selected=null">
  <h3>{{selected.name}} · 需求 {{selected.qty}} 件</h3><p class="hint">{{partText(selected)}}</p>
  <p v-if="finding">正在查询本机 PartsStudio…</p>
  <p v-if="lookupErr" class="notice">{{lookupErr}} <button v-if="DESKTOP" class="link" @click="async()=>{if(await startStudio())lookup(selected)}">启动工作台并重试</button></p>
  <p v-else-if="hits&&!hits.length" class="hint">当前商品库内未找到符合主要参数的候选，可先保留需求再手动匹配。</p>
  <div v-for="part of hits||[]" :key="part.code" class="compare-row">
   <div><b>{{part.code}} · {{part.model}}</b><small>{{part.brand}} · {{part.package}} · {{part.name}}</small><small :class="{warn:part.fit.rank}">{{part.fit.note}}</small></div>
   <div>起购 {{part.minBuy}}<small>预计实购 {{part.fit.planned}}</small></div>
   <button class="btn btn-sm" @click="choose(part)">选用</button>
  </div>
  <div class="modal-actions"><button class="btn" @click="selected=null">取消</button><button class="btn btn-blue" @click="async()=>{await appendCart([selected],selected.label);selected=null}">仅加入需求</button></div>
 </Modal>
</section>
</template>
