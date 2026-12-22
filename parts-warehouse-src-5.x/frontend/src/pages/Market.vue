<script setup>
import {ref,computed,onActivated,onDeactivated,watch} from "vue"
import {state,ask,go,toast} from "../state.js"
import {post,DESKTOP} from "../api.js"
import {flushCart,loadCart,number,stamp} from "../flows.js"
import {center,native,money,shortMoney,startStudio,purchaseTotals,topupRisk} from "../market.js"
import Modal from "../components/Modal.vue"
import Checkout from "../components/Checkout.vue"
import CouponSync from "../components/CouponSync.vue"
import PricedBatch from "../components/PricedBatch.vue"
const board=ref(null),busy=ref(false),prefs=ref(false),q=ref(""),tab=ref("matches"),page=ref(1),failure=ref(""),qualKey=ref(null)
const quote=ref(null),loading=ref(false),issue=ref(""),filter=ref("all"),now=()=>Date.now()
const checking=ref(false),entered=ref(null),focus=ref(""),expanded=ref(false)
const estimateSheet=ref(null)
function expandPrices(event){
 const summary=event.currentTarget,sheet=estimateSheet.value
 if(summary.parentElement.open||getComputedStyle(sheet).position!=="sticky")return
 const before=summary.getBoundingClientRect().top
 requestAnimationFrame(()=>{
   if(!summary.isConnected||!summary.parentElement.open||sheet.offsetHeight+88<=innerHeight)return
   // 展开后明细比窗口高时，按网格中的原位置补偿吸顶偏移，避免标题跳到工具栏后面。
   const start=sheet.parentElement.getBoundingClientRect().top
   const top=start+summary.getBoundingClientRect().top-sheet.getBoundingClientRect().top
   const anchor=Math.max(76,Math.min(before,innerHeight-104))
   window.scrollBy({top:top-anchor,behavior:"instant"})
 })
}
// 跟踪试算区的自然高度。明细展开或字号变化时，保留页面的单一滚动条。
watch(estimateSheet,(el,_,cleanup)=>{
 if(!el||typeof ResizeObserver==="undefined")return
 const observer=new ResizeObserver(([entry])=>{
   const height=entry.borderBoxSize?.[0]?.blockSize??el.offsetHeight
   if(height)el.style.setProperty("--sheet-height",Math.ceil(height)+"px")
 })
 observer.observe(el)
 cleanup(()=>observer.disconnect())
})
const scenario=computed(()=>quote.value?.scenarios?.find(x=>x.dropPercent===quote.value.dropPercent))
const sourceLabel=computed(()=>quote.value?.capturedAt ? "购物车核价 · "+new Date(quote.value.capturedAt).toLocaleTimeString("zh-CN",{hour12:false}) :
  ({entered:"已填全部券前小计",mixed:"手填与历史混合",history:"历史报价"})[quote.value?.priceSource])
function keepPrice(q){
 quote.value=q
 entered.value={version:q.version,capturedAt:q.capturedAt,dropPercent:q.dropPercent,observed:q.lines.filter(x=>x.entered).map(x=>({code:x.code,qty:x.actual,amountCents:x.amountCents,excluded:x.excluded}))}
}
function resetInput(){entered.value=null;price()}
watch(()=>state.cartVersion,()=>{entered.value=null;checking.value=false})
const per=10
const labels={public:"公开券",held:"已领",used:"已用",ignore:"已忽略"}
const sourceLabels={website:"官网核对",paste:"粘贴核对",archive:"券包表核对"}
const savedQuote=computed(()=>quote.value&&!state.cartDirty&&quote.value.version===state.cartVersion)
const issueGroups=computed(()=>{
 const groups=new Map()
 for(const {error,code,line} of quote.value?.issues||[]){
  if(!groups.has(error))groups.set(error,[])
  groups.get(error).push(code||"第 "+line+" 行")
 }
 return [...groups].sort((a,b)=>b[1].length-a[1].length)
})
const options=computed(()=>new Map(savedQuote.value ? quote.value.opportunities.map(x=>[x.key,x]) : []))
const priority={applied:0,available:1,short:2,partial:3,sameBrand:4,orderLimit:4}
const source=computed(()=>(board.value?.coupons||[]).map(c=>{
 const offer=options.value.get(c.key)
 const rank=priority[offer?.status]??(c.mark==="held"&&c.expiring?5:6)
 return {...c,offer,rank}
}).sort((a,b)=>a.rank-b.rank||(a.rank===1?b.offer.extraSavingCents-a.offer.extraSavingCents:
 a.rank===2?a.offer.gapCents-b.offer.gapCents:0)))
const qual=computed(()=>source.value.find(c=>c.key===qualKey.value))
const availableLines=computed(()=>{
 const c=qual.value
 if(!c?.offer||!savedQuote.value)return []
 return quote.value.lines.filter(x=>!x.excluded&&x.couponBrandId===c.offer.brandId&&(!c.categories.length||c.categories.includes(x.category)))
})
const categories=[
 ["matches","与我相关",c=>c.mark==="held"||c.mark==="public"&&!c.blocked&&(c.relevant||c.offer)],
 ["held","我已领",c=>c.mark==="held"],
 ["bargains","低门槛",c=>c.bargain&&c.eligible],
 ["all","全部品牌券",c=>!["used","ignore"].includes(c.mark)],
 ["archive","已用和忽略",c=>["used","ignore"].includes(c.mark)]
]
const groups=computed(()=>categories.map(([id,title,match])=>({id,title,items:source.value.filter(match)})))
const current=computed(()=>groups.value.find(t=>t.id===tab.value)?.items||[])
const focused=(c,id)=>id==="expiry"?c.mark==="held"&&c.expiring:c.offer?.status===id
const shortcuts=computed(()=>[["applied","已计入"],["available","领后可省"],["short","门槛未满"],["expiry","48 小时内到期"]]
 .map(([id,label])=>({id,label,count:source.value.filter(c=>focused(c,id)).length})).filter(s=>s.count||s.id===focus.value))
const results=computed(()=>{
 const term=q.value.trim().toLowerCase()
 return current.value.filter(c=>(filter.value!=="watch"||c.watched)&&(!focus.value||focused(c,focus.value))
   &&(!term||[c.name,c.brand,c.id,...c.matches.flatMap(n=>[n.name,n.code])].join(" ").toLowerCase().includes(term)))
})
const items=computed(()=>results.value.slice((page.value-1)*per,page.value*per))
const active=computed(()=>board.value?.prefs.mode!=="off")
const muted=computed(()=>board.value?.prefs.muteUntil&&Date.parse(board.value.prefs.muteUntil)>now())
const visiblePay=computed(()=>quote.value?.lines?.length)
const totals=computed(()=>purchaseTotals(quote.value?.lines))
const hasCoded=computed(()=>state.cart.some(c=>/^C\d{3,12}$/i.test(c.code||"")))
let seq=0,est=0
watch([q,tab,filter,focus],()=>page.value=1)
watch(()=>results.value.length,n=>{page.value=Math.min(page.value,Math.max(1,Math.ceil(n/per)))})
function choose(id,quick="",search=""){tab.value=id;page.value=1;filter.value="all";q.value=search;focus.value=quick}
function jump(){choose(state.marketTab||"matches")}
watch(()=>state.marketJump,jump)
let opened=false
let nextRefresh
function schedule(){
 clearTimeout(nextRefresh)
 if(!board.value||state.page!=="market")return
 const time=Date.parse(board.value.now)
 const dates=[Date.parse(board.value.fetchedAt)+86400000]
 for(const c of board.value.coupons)dates.push(Date.parse(c.end)+1000,Date.parse(c.end)-48*3600000)
 const next=dates.filter(d=>d>time).sort((a,b)=>a-b)[0]
 if(next)nextRefresh=setTimeout(expire,Math.min(2147483647,Math.max(next-now()+100,500)))
}
function expire(){
 if(state.page!=="market")return
 if(checking.value||busy.value)nextRefresh=setTimeout(expire,3000)
 else load()
}
onDeactivated(()=>clearTimeout(nextRefresh))
onActivated(async()=>{
 if(!opened){jump();opened=true}
 if(!await loadCart()){failure.value="无法读取采购清单，请重新读取。";return}
 await load("auto")
})
async function load(refresh="cache",autoQuote=true){
 const k=++seq
 busy.value=true;failure.value=""
 try{
   if(!state.cartReady&&!await loadCart()||!await flushCart())throw new Error("采购清单未保存，请先回到采购页处理。")
   const d=await post("/api/market/read",{refresh},{quiet:true})
   if(k!==seq)return
   const firstRead=!board.value?.coupons.length
   const refreshQuote=autoQuote||d.fetchedAt!==board.value?.fetchedAt||d.stale!==board.value?.stale
   board.value=d;state.marketCount=d.stale||d.prefs.mode==="off"?0:d.relevant
   if(firstRead&&!hasCoded.value&&tab.value==="matches"&&!q.value&&filter.value==="all"&&!focus.value
      &&!current.value.length&&d.coupons.length)choose("all")
   schedule()
   if(refreshQuote&&hasCoded.value)price()
   if(refresh==="force"&&!d.problem)toast("已更新 "+number(d.coupons.length)+" 张有效期内的公开券")
 }catch(e){if(k===seq)failure.value=e.message}finally{if(k===seq)busy.value=false}
}
async function prepareWallet(){
 if(!board.value?.fetchedAt||board.value.stale)await load("force",false)
 if(!board.value?.fetchedAt||board.value.stale)throw new Error("暂时无法刷新公开活动，请联网后重试")
}
function syncCoupons(){
 est++
 quote.value=null
 loading.value=false
 focus.value=""
 return load("cache")
}
async function save(fields){
 if(busy.value)return
 busy.value=true
 try{
   const d=await post("/api/market/preferences",fields)
   board.value.prefs=d.prefs
   if(d.prefs.mode==="off"||fields.mute)state.marketNotice=null
   if("mark" in fields){quote.value=null;est++;loading.value=false}
   await load(fields.mode&&fields.mode!=="off"?"auto":"cache","mark" in fields)
   return true
 }catch{return false}finally{busy.value=false}
}
async function mark(c,kind){
 if(kind==="held"&&!await ask([c.name,c.brand+" · 满 "+shortMoney(c.threshold)+" 减 "+shortMoney(c.amount),
   c.condition?"请确认满足「"+c.condition+"」，且这张券已在本人立创账号中领取、尚未使用。":"请确认这张券已在本人立创账号中领取、尚未使用。",
   "只在本机标为已领，对应的估算会更新。"].join("\n"),{okText:"确认已领"}))return
 if(await save({key:c.key,mark:kind,qualified:kind==="held"&&!!c.condition})){
   qualKey.value=null
   if(focus.value&&!results.value.length)focus.value=""
   toast(c.brand+" · "+({held:"已记录持券",public:"已恢复为公开券",used:"已标为已用，可在已用和忽略中恢复",ignore:"已忽略，可在已用和忽略中恢复"})[kind])
 }
}
async function price(){
 if(!await flushCart())return
 const k=++est,v=state.cartVersion
 quote.value=null;issue.value="";loading.value=true
 try{
   const d=await post("/api/market/estimate",entered.value?.version===v?entered.value:{version:v},{quiet:true})
   if(k===est)quote.value={...d.quote,version:v,capturedAt:entered.value?.version===v?entered.value.capturedAt:undefined}
 }catch(e){if(k===est)issue.value=e.message}
 finally{if(k===est)loading.value=false}
}
async function tray(){
 try{await native("tray");prefs.value=false}catch{}
}
async function retry(){if(await startStudio())price()}
function losesShipping(offer){
 return offer.status==="available"&&quote.value.reachesShippingAmount&&
    quote.value.payCents-offer.extraSavingCents<quote.value.shippingThresholdCents
}
function matchingLabel(c){
 const first=c.matches[0]
 if(!first)return c.categories.join(" / ")||(c.watched?"已关注品牌":c.name)
 return first.label+" · "+first.name+" × "+number(first.qty)+(first.review?"（待核对）":c.matches.length>1?" 等 "+c.matches.length+" 项":"")
}
function verdict(c){
 if(c.mark==="ignore"||c.mark==="used")return "不参与试算"
 if(c.blocked)return c.blocked
 if(board.value.stale||c.offer?.status==="stale")return "刷新活动后核对"
 if(c.condition&&c.mark==="public")return "需确认"+c.condition
 const x=c.offer
 if(x){
  if(x.status==="applied")return (quote.value.complete?"已计入 ":"已核行抵扣 ")+money(x.savingCents)
  if(x.status==="available")return (x.replacesKey?"换券多省 ":"领后可省 ")+money(x.extraSavingCents)
  if(x.status==="short")return (quote.value.complete?"还差 ":"已核行差 ")+money(x.gapCents)
  if(x.status==="sameBrand")return "同品牌已选更优或等额券"
  if(x.status==="orderLimit")return "已选其他 5 张券"
  return "待核完整清单"
 }
 if(savedQuote.value){
  const brand=quote.value.lines.filter(x=>x.couponBrandId&&x.couponBrandId===String(c.brandId))
  if(brand.length)return brand.every(x=>x.excluded)?"商品已排除":"类目未匹配"
 }
 return matchingLabel(c)
}
function expiry(c){
 return c.end.slice(5,7)+" 月 "+c.end.slice(8,10)+" 日 "+c.end.slice(11,16)+" 截止"
}
</script>
<template>
<section class="market-page">
 <div class="page-title">
  <div><h1>立创领券</h1><p v-if="board?.fetchedAt">公开活动更新于 {{stamp(board.fetchedAt)}}（北京时间）</p><p v-else>在本机匹配采购清单、项目缺料和补货建议。</p></div>
  <div class="actions coupon-actions">
   <button class="btn" @click="prefs=true" :disabled="!board"><svg class="ic"><use href="#i-bell"/></svg>{{muted?"提醒已静音":active?"提醒设置":"开启提醒"}}</button>
   <button class="btn" @click="load('force')" :disabled="busy"><svg class="ic"><use href="#i-refresh"/></svg>{{busy?"正在更新":"刷新活动"}}</button>
   <CouponSync :prepare="prepareWallet" :disabled="busy" @synced="syncCoupons"/>
   <button class="btn btn-blue" @click="center">去商城领券 <svg class="ic ic-sm"><use href="#i-external"/></svg></button>
  </div>
 </div>
 <p v-if="failure" role="alert" class="notice bad">{{failure}} <button class="link" @click="load()">重试</button></p>
 <p v-if="!board&&!failure" class="hint">正在核对优惠与本机库存…</p>
 <template v-if="board">
  <div class="notice" v-if="board.problem||board.stale&&board.fetchedAt">{{board.problem}} {{board.stale?"活动记录超过 24 小时或时间有误，已暂停抵扣和提醒。":"仍在使用上次记录。"}}</div>
  <div class="market-layout">
   <div class="coupon-book" :aria-busy="busy">
    <div class="market-tabs" role="group" aria-label="优惠券筛选">
     <button v-for="t in groups" :key="t.id" @click="choose(t.id)" :aria-pressed="t.id===tab">{{t.title}} <em>{{number(t.items.length)}}</em></button>
    </div>
    <div class="deal-find">
      <label><svg class="ic"><use href="#i-search"/></svg><input v-model="q" type="search" aria-label="查找品牌券" placeholder="搜品牌、券号或关联物料"></label>
      <button class="btn btn-sm" :aria-pressed="filter==='watch'" @click="filter=filter==='watch'?'all':'watch'">{{filter==='watch'?"✓ ":""}}只看关注 {{board.prefs.watched.length||""}}</button>
    </div>
    <div v-if="shortcuts.length" class="coupon-shortcuts" role="group" aria-label="按本单试算或有效期筛选">
      <button v-for="s in shortcuts" :key="s.id" :aria-pressed="focus===s.id" :class="{warn:s.id==='expiry'}" @click="choose('matches',focus===s.id?'':s.id)">{{s.label}} <b>{{s.count}}</b></button>
    </div>
    <div class="search-status actions" v-if="q||filter!=='all'||focus">
      <span role="status">筛出 {{results.length}} / {{current.length}} 张券</span>
      <button class="link" @click="choose(tab)">清除筛选</button>
    </div>
    <p class="deal-caption" v-if="tab==='matches'&&savedQuote">{{sourceLabel}} · 按折后券前小计核算。公开券逐张比较，节省金额不能相加。</p>
    <p class="deal-caption" v-else-if="tab==='matches'">按采购、缺料和关注品牌匹配。确认料号后，可查看本单差额和抵扣。</p>
    <p class="deal-caption" v-else-if="tab==='bargains'">满减门槛扣去面额后不超过 5 元，且面额至少占门槛的 60%。</p>
    <p class="deal-caption" v-else-if="tab==='held'">核对时间以券面记录为准，手动标记仅在本机保存。结算后请标为已用。</p>
    <p class="deal-caption" v-else-if="tab==='archive'">只显示仍在有效期内的记录。恢复后需重新确认持券。</p>
    <p class="deal-caption" v-else>有效期按北京时间计算。公开活动的领取资格与剩余名额以商城为准。</p>
    <article v-for="c in items" :key="c.key" class="voucher" :class="{owned:c.mark==='held',restricted:c.blocked||['used','ignore'].includes(c.mark)}">
     <button class="value-stub" @click="qualKey=c.key" :aria-label="c.name+' 条件 · 满 '+shortMoney(c.threshold)+' 减 '+shortMoney(c.amount)">
      <strong :class="{long:shortMoney(c.amount).length>5}">{{shortMoney(c.amount)}}</strong>
      <span v-if="c.threshold">满 {{shortMoney(c.threshold)}} <span>可用</span></span>
      <span v-else>无金额门槛</span>
     </button>
     <div class="deal-mid">
      <div class="deal-heading"><button class="deal-brand" :title="c.brand+' · '+c.name" @click="qualKey=c.key">{{c.brand}}</button>
       <button class="star-brand" :disabled="busy" :title="c.watched?'取消关注':'关注品牌'" :aria-label="(c.watched?'取消关注':'关注')+c.brand" :aria-pressed="c.watched" @click="save({key:c.key,watch:!c.watched})">{{c.watched?"★":"☆"}}</button>
       <span class="deal-status" :class="{good:c.mark==='held'}">{{c.mark==='held'?'✓ ':''}}{{labels[c.mark]}}</span>
      </div>
      <button v-if="!c.offer||c.offer.status==='stale'" class="deal-tie" :class="{warn:c.blocked||c.condition&&c.mark==='public'}" @click="qualKey=c.key" :title="verdict(c)">{{verdict(c)}}</button>
      <button v-else-if="c.matches.length" class="deal-tie with-offer" @click="qualKey=c.key" :title="matchingLabel(c)">{{matchingLabel(c)}}</button>
      <small class="deal-expiry" :class="{warn:c.expiring}" :title="stamp(c.end)+' 截止（北京时间）'">{{expiry(c)}}<span v-if="c.expiring"> · 即将到期</span></small>
      <small v-if="sourceLabels[c.markSource]" class="deal-source">{{sourceLabels[c.markSource]}} · {{stamp(c.markAt)}}</small>
      <button v-if="c.offer&&c.offer.status!=='stale'" class="coupon-impact" @click="qualKey=c.key" :title="verdict(c)" :class="{good:c.rank<=1,warn:c.rank===2}">
       <strong>{{verdict(c)}}</strong>
       <small>计券 {{money(c.offer.subtotalCents)}}<span v-if="c.offer.marginCents>0"> · 超出 {{money(c.offer.marginCents)}}</span></small>
       <small v-if="!c.offer.gapCents&&c.offer.simulatedGapCents" class="warn">再降 {{quote.dropPercent}}% 将差 {{money(c.offer.simulatedGapCents)}}</small>
       <small v-if="losesShipping(c.offer)" class="warn">用券后低于 {{money(quote.shippingThresholdCents)}}，需比较运费</small>
      </button>
     </div>
     <div class="deal-controls">
      <template v-if="c.mark==='held'"><button class="btn btn-sm" :disabled="busy" @click="mark(c,'used')">标为已用</button><button class="link minor-action" :disabled="busy" @click="mark(c,'public')">撤销已领</button></template>
      <template v-else-if="c.mark==='public'"><button v-if="!c.blocked" class="btn btn-sm" :disabled="board.stale||busy" @click="mark(c,'held')">标为已领</button><button class="link minor-action" :disabled="busy" @click="mark(c,'ignore')">忽略</button></template>
      <button v-else class="link" :disabled="busy" @click="mark(c,'public')">恢复</button>
     </div>
    </article>
    <div v-if="!items.length" class="market-empty">
     <svg class="ic"><use href="#i-ticket"/></svg>
     <b>{{!board.fetchedAt?"还没有公开活动记录":q||filter==='watch'||focus?"没有符合条件的券":tab==="held"?"暂无已领券":tab==="matches"?"当前没有匹配的品牌券":"这里暂时没有券"}}</b>
     <button v-if="!board.fetchedAt" class="link" @click="load('force')" :disabled="busy">读取立创公开活动</button>
     <button v-else-if="tab!=='all'" class="link" @click="choose('all','',q)">{{q?'到全部品牌券中搜索':'浏览全部品牌券'}} →</button>
     <button v-else-if="!board.coupons.length" class="link" @click="load('force')" :disabled="busy">刷新有效活动</button>
    </div>
    <div v-if="results.length>per" class="actions deal-nav"><small>{{page}} / {{Math.ceil(results.length/per)}} 页</small><button class="btn btn-sm" :disabled="page===1" @click="page--; $el.scrollIntoView()">上一页</button><button class="btn btn-sm" :disabled="page*per>=results.length" @click="page++; $el.scrollIntoView()">下一页</button></div>
   </div>
   <aside ref="estimateSheet" class="estimate-sheet" :class="{collapsible:state.cart.length,expanded}">
    <button v-if="state.cart.length" class="estimate-toggle" :aria-expanded="expanded" aria-controls="estimate-details" @click="expanded=!expanded">
     <span v-if="loading">正在核价…</span>
     <span v-else-if="savedQuote&&visiblePay">{{sourceLabel}} · {{quote.complete?'预计券后':'已核行'}} <b>{{money(quote.payCents)}}</b></span>
     <span v-else>{{issue?'暂时无法核价':'本单待核价'}}</span>
     <span>{{expanded?"收起":"展开试算"}} <svg class="ic ic-sm"><use href="#i-chevron-down"/></svg></span>
    </button>
    <div id="estimate-details">
    <div class="agenda-head"><h2>本单试算</h2><button class="link" @click="go('purchase')">采购清单 →</button></div>
    <template v-if="!state.cart.length">
      <p class="invoice-intro">还没选料号</p><p class="hint">先把确实要买的物料加入清单，再按起购量和阶梯价算一遍。</p>
      <button class="plan-entry" @click="go('boms')">项目缺料 <b>{{board.needs.counts.bom||0}} 行 ↗</b></button>
      <button class="plan-entry" @click="go('lowstock')">补货建议 <b>{{board.needs.counts.low||0}} 行 ↗</b></button>
    </template>
    <div v-else>
     <p v-if="loading" class="hint">核对起购量和历史报价…</p>
     <div v-else-if="issue"><p class="warn">{{issue}}</p><button v-if="entered" class="link" @click="resetInput">清除手填价重试</button><button v-if="DESKTOP" class="link" @click="retry">启动 PartsStudio 并重试</button></div>
     <template v-else-if="savedQuote">
      <div v-if="visiblePay" class="receipt-breakdown">
       <div>{{quote.complete?sourceLabel:'已核商品小计'}} <b>{{money(quote.subtotalCents)}}</b></div>
       <div>已领抵扣 · {{quote.applied.length}} 张 <b class="good">−{{money(quote.discountCents)}}</b></div>
       <div class="receipt-total">{{quote.complete?"预计实付":"已核商品券后"}} <b>{{money(quote.payCents)}}</b></div>
       <p v-if="totals.extra" class="line-detail"><span>已核需求 {{number(totals.requested)}} 件 · 实购 {{number(totals.actual)}} 件</span><span class="warn">按起购量和倍数多购 {{number(totals.extra)}} 件</span></p>
       <p class="hint">{{quote.reachesShippingAmount?'已达 9.90 元金额条件，需核实免邮资格。':quote.complete?'未达 9.90 元金额条件。':'清单不完整，暂不判断免邮。'}}未含运费。</p>
       <section v-if="quote.complete" class="threshold-check">
        <p v-if="quote.priceSource==='mixed'" class="warn">还有 {{quote.lines.length-quote.enteredCount}} 行按历史价。</p>
        <p v-if="quote.enteredCount">较历史券后 {{money(quote.historical.payCents)}} <b :class="quote.payChangeCents>0?'warn':'good'">{{quote.payChangeCents===0?'持平':(quote.payChangeCents>0?'多付 ':'少付 ')+money(Math.abs(quote.payChangeCents))}}</b></p>
        <p v-for="c in quote.lost" :key="c.key" class="warn">{{c.name}}{{c.reason}}<template v-if="c.gapCents">，差 {{money(c.gapCents)}}</template></p>
        <p v-if="scenario?.lost.length" class="warn">再降 {{scenario.dropPercent}}% 会少用 {{scenario.lost.length}} 张原券，预计实付 {{money(scenario.payCents)}}。</p>
        <p v-else-if="scenario?.shippingAtRisk" class="warn">再降 {{scenario.dropPercent}}% 将低于 9.90 元。</p>
        <p v-else-if="scenario&&quote.applied.length">未填行再降 {{scenario.dropPercent}}% 仍满足用券门槛。</p>
        <button class="btn btn-blue" @click="checking=true">核对商城折后价</button>
        <button class="link" v-if="quote.enteredCount" @click="resetInput">恢复历史价</button>
       </section>
       <details><summary @click="expandPrices">实购量与价格 · {{quote.lines.length}} 行</summary><p v-for="line in quote.lines" :key="line.code" class="line-detail"><strong>{{line.code}} · {{money(line.amountCents)}}</strong><span>需求 {{line.requested}} · 实购 {{line.actual}} · 起购 {{line.minimum}}</span><small>{{line.entered?'手填小计':line.quotedAt.slice(0,10)+(line.bomEstimate?' BOM 折后估价':' 报价')}}{{line.excluded?' · 不计券':''}} {{line.review.join('、')}}</small></p></details>
       <p v-for="x in quote.applied" :key="x.key" class="good">{{x.brand}} 已计入 {{money(x.savingCents)}}<small>计券 {{money(x.subtotalCents)}} · 超门槛 {{money(x.marginCents)}}</small></p>
       <p v-if="quote.topups.length" class="hint">以下每项单独比较，不叠加。</p>
       <p v-for="x in quote.topups" :key="x.key+x.code" class="line-detail">
        <strong>{{x.code}} 再买 {{number(x.extraQty)}} 件{{x.kind==='tier'?' · 阶梯价':''}}</strong>
        <span>实购 {{number(x.actual)}} 件，预计少付 {{money(x.reduceCents)}}，改量后请重新核价</span>
        <span class="warn" v-if="x.priceRisk||x.simulatedGapCents">{{topupRisk(x,quote.dropPercent)}}</span>
        <span class="warn" v-if="x.lost?.length">少用 {{x.lost.length}} 张原券</span>
        <span class="warn" v-if="!x.reachesShippingAmount">加量后还需比较运费</span>
       </p>
      </div>
      <details v-if="quote.issues.length" class="quote-issues">
       <summary @click="expandPrices">{{quote.issues.length}} 项待核，未计入金额</summary>
       <p v-for="[reason,codes] in issueGroups" :key="reason">{{reason}} · {{codes.length}} 项<small>{{codes.join('、')}}</small></p>
      </details>
     </template>
     <p v-else class="hint">{{state.cart.length}} 行待核，请先为清单选择立创编码。</p>
     <div class="price-actions">
      <button class="btn" @click="price" :disabled="busy||loading">重新试算</button>
      <PricedBatch :disabled="busy||loading" :highlight="!!savedQuote&&!quote.complete" @cart-reloaded="price"/>
     </div>
    </div>
    <button class="ask-codex" @click="go('assistant')"><svg class="ic"><use href="#i-spark"/></svg>查看备料建议 <span>→</span></button>
    <small class="deal-foot">只计算已确认持有的有效券。同一品牌取一张，每单最多五张。不会自动加购。</small>
    </div>
   </aside>
  </div>
 </template>
 <Checkout v-if="checking&&savedQuote" :initial="quote" @apply="keepPrice" @close="checking=false"/>
 <Modal v-if="prefs&&board" @close="prefs=false">
  <h3>领券提醒</h3>
  <p class="hint">运行时每 6 小时检查一次公开活动，返回前台时会补查。相同的券只提醒一次，已领券到期前 48 小时再提醒一次。</p>
  <div class="market-settings">
   <label v-for="[v,title,desc] of [['matched','只提醒相关机会','关注品牌、采购清单和缺料里值得看的券'],['digest','加上新低门槛券','合并为一条提醒，不逐张打扰'],['off','关闭自动检查','仍可以手动刷新']]" :key="v">
    <input type="radio" name="mode" :checked="board.prefs.mode===v" @change="save({mode:v})" :disabled="busy"><span>{{title}}<small>{{desc}}</small></span>
   </label>
  </div>
  <label v-if="DESKTOP" class="check"><input type="checkbox" :checked="board.prefs.desktop" :disabled="busy||!active" @change="save({desktop:$event.target.checked})"> 在后台时使用 Windows 通知</label>
  <p class="hint" v-if="muted">静音至 {{stamp(board.prefs.muteUntil)}}（北京时间）</p>
  <div v-if="active" class="actions"><button class="link" v-if="muted" @click="save({mute:0})">取消静音</button><template v-else><button class="link" @click="save({mute:1})">静音一天</button><button class="link" @click="save({mute:7})">静音七天</button></template></div>
  <p class="hint" v-if="DESKTOP">收至托盘后仍可提醒，单击托盘图标返回。退出程序后停止检查。</p>
  <div class="modal-actions"><button v-if="DESKTOP&&active" class="btn" @click="tray">收至托盘</button><button class="btn btn-blue" @click="prefs=false">完成</button></div>
 </Modal>
 <Modal v-if="qual" @close="qualKey=null">
   <h3>{{qual.name}}</h3><p>{{qual.brand}} · 满 {{shortMoney(qual.threshold)}} 减 {{shortMoney(qual.amount)}}</p>
   <p class="hint">{{stamp(qual.start)}} 至 {{stamp(qual.end)}}（北京时间）</p>
   <p>{{qual.categories.join('、')||'品牌商品'}} · {{qual.blocked||qual.condition||'以商城结算条件为准'}}</p>
   <p class="hint">券号 {{qual.id}} · {{labels[qual.mark]}}<template v-if="sourceLabels[qual.markSource]"> · {{sourceLabels[qual.markSource]}} {{stamp(qual.markAt)}}（北京时间）</template><template v-else-if="qual.mark!=='public'"> · 本机标记</template>。资格和名额请在商城核实。</p>
   <section v-if="availableLines.length" class="threshold-check">
     <b>{{verdict(qual)}}</b>
     <div v-if="qual.threshold" class="margin-meter"><i :class="{miss:qual.offer.gapCents}" :style="{width:Math.min(100,qual.offer.subtotalCents*100/qual.threshold)+'%'}"></i></div>
     <p>{{sourceLabel}} · 计券 {{money(qual.offer.subtotalCents)}}</p>
     <p v-if="qual.offer.status==='available'"><template v-if="qual.offer.replacesKey">替换「{{options.get(qual.offer.replacesKey)?.name}}」后，</template>本单预计 {{money(quote.payCents-qual.offer.extraSavingCents)}}，未计运费。</p>
     <p v-if="losesShipping(qual.offer)" class="warn">用券后低于 {{money(quote.shippingThresholdCents)}}，请核对免邮资格。</p>
     <div class="plan-entry" v-for="line in availableLines" :key="line.code">
       <span>{{line.code}} × {{number(line.actual)}} · {{line.entered?"券前小计":"历史报价"}}</span><b>{{money(line.amountCents)}}</b>
     </div>
   </section>
   <template v-if="qual.matches.length">
    <p class="hint">同品牌的采购清单和未列缺口。各批需求单独核对，数量不能直接相加。</p>
    <div v-for="(m,i) in qual.matches" :key="i" class="plan-entry">{{m.name}} × {{m.qty}} <small>{{m.label}}{{m.review?" · 待核对":""}}</small></div>
   </template>
   <div v-if="qual.matches.some(m=>m.source!=='cart')" class="actions"><button class="link" @click="go('assistant');qualKey=null">核对这些需求 →</button></div>
   <div class="modal-actions"><button class="btn" @click="qualKey=null">关闭</button><button class="btn" v-if="qual.mark==='held'" :disabled="busy" @click="mark(qual,'public')">撤销已领</button><button v-else-if="qual.mark==='public'&&!qual.blocked" class="btn" :disabled="busy||board.stale" @click="mark(qual,'held')">标为已领</button><button class="btn btn-blue" @click="center">打开领券中心</button></div>
 </Modal>
</section>
</template>

<style scoped>
.quote-issues {margin-top:14px; line-height:1.6}
.quote-issues summary {cursor:pointer; color:var(--ink)}
.quote-issues p {margin:8px 0 0; font-size:var(--fs-xs)}
.quote-issues small {display:block; color:var(--text-2)}
.price-actions {display:flex; gap:8px; flex-wrap:wrap; margin-top:15px}
.price-actions :deep(.btn) {flex:1 1 auto; padding-inline:10px}
</style>
