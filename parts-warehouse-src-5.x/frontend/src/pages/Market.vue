<script setup>
import {ref,computed,onActivated,watch} from "vue"
import {state,ask,go,toast} from "../state.js"
import {post,DESKTOP} from "../api.js"
import {flushCart,loadCart,number,stamp} from "../flows.js"
import {center,native,money,shortMoney,startStudio} from "../market.js"
import Modal from "../components/Modal.vue"
import Checkout from "../components/Checkout.vue"
const board=ref(null),busy=ref(false),prefs=ref(false),q=ref(""),tab=ref("matches"),page=ref(1),failure=ref(""),qual=ref(null)
const quote=ref(null),loading=ref(false),issue=ref(""),filter=ref("all"),now=()=>Date.now()
const checking=ref(false), entered=ref(null)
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
const labels={public:"未确认",held:"已领可用",used:"已用",ignore:"已忽略"}
const categories=[
 ["matches","匹配需求",c=>c.relevant&&c.eligible],
 ["held","我已领",c=>c.mark==="held"],
 ["bargains","低门槛",c=>c.bargain&&c.eligible],
 ["all","全部品牌券",c=>!["used","ignore"].includes(c.mark)],
 ["archive","已用和忽略",c=>["used","ignore"].includes(c.mark)]
]
const source=computed(()=>board.value?.coupons||[])
const groups=computed(()=>categories.map(([id,title,match])=>({id,title,items:source.value.filter(match)})))
const current=computed(()=>groups.value.find(t=>t.id===tab.value)?.items||[])
const results=computed(()=>current.value.filter(c=>(filter.value!=="watch"||c.watched)&&[c.name,c.brand,...c.matches.map(n=>n.name)].join(" ").toLowerCase().includes(q.value.trim().toLowerCase())))
const items=computed(()=>results.value.slice((page.value-1)*per,page.value*per))
const urgent=computed(()=>source.value.filter(x=>x.mark==="held"&&x.expiring).length)
const active=computed(()=>board.value?.prefs.mode!=="off")
const muted=computed(()=>board.value?.prefs.muteUntil&&Date.parse(board.value.prefs.muteUntil)>now())
const visiblePay=computed(()=>quote.value?.lines?.length)
const savedQuote=computed(()=>quote.value&&!state.cartDirty&&quote.value.version===state.cartVersion)
const hasCoded=computed(()=>state.cart.some(c=>/^C\d{3,12}$/i.test(c.code||"")))
let seq=0,est=0
watch([q,tab,filter],()=>page.value=1)
function jump(){tab.value=state.marketTab||"matches";page.value=1;filter.value="all";q.value=""}
watch(()=>state.marketJump,jump)
let opened=false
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
   board.value=d;state.marketCount=d.stale||d.prefs.mode==="off"?0:d.relevant
   if((d.stale||!d.coupons.length)&&!q.value&&tab.value==="matches"&&!d.relevant)tab.value="all"
   if((page.value-1)*per>=results.value.length)page.value=Math.max(1,Math.ceil(results.value.length/per))
   if(autoQuote&&hasCoded.value)price()
 }catch(e){if(k===seq)failure.value=e.message}finally{if(k===seq)busy.value=false}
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
 }catch{}finally{busy.value=false}
}
async function mark(c,kind){
 if(kind==="held"&&!await ask([c.name,c.condition?"请确认满足「"+c.condition+"」，且这张券已在本人立创账号中领取、尚未使用。":"请确认这张券已在本人立创账号中领取、尚未使用。","只在本机标为已领，对应的估算会更新。"].join("\n"),{okText:"确认已领"}))return
 await save({key:c.key,mark:kind})
 qual.value=null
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
function row(c){return board.value.needs.items.filter(x=>x.source!=="cart"&&c.matches.some(m=>m.name===x.name&&m.source===x.source&&m.label===x.label))}
</script>
<template>
<section class="market-page">
 <div class="page-title">
  <div><h1>立创领券</h1><p v-if="board?.fetchedAt">公开活动更新于 {{stamp(board.fetchedAt)}}（北京时间）</p><p v-else>在本机匹配采购清单、项目缺料和补货建议。</p></div>
  <div class="actions">
   <button class="btn" @click="prefs=true" :disabled="!board"><svg class="ic"><use href="#i-bell"/></svg>{{muted?"提醒已静音":active?"提醒设置":"开启提醒"}}</button>
   <button class="btn" @click="load('force')" :disabled="busy"><svg class="ic"><use href="#i-refresh"/></svg>{{busy?"正在更新":"刷新活动"}}</button>
   <button class="btn btn-blue" @click="center">去商城领券 <svg class="ic ic-sm"><use href="#i-external"/></svg></button>
  </div>
 </div>
 <p v-if="failure" role="alert" class="notice bad">{{failure}} <button class="link" @click="load()">重试</button></p>
 <p v-if="!board&&!failure" class="hint">正在核对优惠与本机库存…</p>
 <template v-if="board">
  <div class="notice" v-if="board.problem||board.stale&&board.fetchedAt">{{board.problem}} {{board.stale?"活动记录超过 24 小时或时间有误，已暂停抵扣和提醒。":"仍在使用上次记录。"}}</div>
  <div class="notice" v-if="urgent">{{urgent}} 张已领券将在 48 小时内到期。 <button class="link" @click="tab='held';q=''">查看已领</button></div>
  <div class="market-layout">
   <div class="coupon-book" :aria-busy="busy">
    <div class="market-tabs" role="group" aria-label="优惠券筛选">
     <button v-for="t in groups" :key="t.id" @click="tab=t.id;q='';filter='all'" :aria-pressed="t.id===tab">{{t.title}} <em>{{number(t.items.length)}}</em></button>
    </div>
    <div class="deal-find">
      <label><svg class="ic"><use href="#i-search"/></svg><input v-model="q" type="search" aria-label="查找品牌券" placeholder="搜品牌、券名或匹配的元件"></label>
      <button class="btn btn-sm" :aria-pressed="filter==='watch'" @click="filter=filter==='watch'?'all':'watch'">{{filter==='watch'?"✓ ":""}}只看关注 {{board.prefs.watched.length||""}}</button>
    </div>
    <div class="search-status actions" v-if="q||filter!=='all'">
      <span role="status">筛出 {{results.length}} / {{current.length}} 张券</span>
      <button class="link" @click="q='';filter='all'">清除筛选</button>
    </div>
    <p class="deal-caption" v-if="tab==='matches'">品牌一致的物料会出现在这里。核准料号和类目后才能判断是否达标。</p>
    <p class="deal-caption" v-else-if="tab==='bargains'">满减门槛扣去面额后不超过 5 元，且面额至少占门槛的 60%。</p>
    <p class="deal-caption" v-else-if="tab==='held'">已领状态由你在本机标记。结算后请标为已用。</p>
    <p class="deal-caption" v-else>有效期按北京时间计算。公开活动的领取资格与剩余名额以商城为准。</p>
    <article v-for="c in items" :key="c.key" class="voucher" :class="{owned:c.mark==='held',restricted:!c.eligible}">
     <button class="value-stub" @click="qual=c" :aria-label="c.name+' 条件'"><strong>{{shortMoney(c.amount)}}</strong><span>满 {{shortMoney(c.threshold)}} 可用</span></button>
     <div class="deal-mid">
      <div><button class="deal-brand" @click="qual=c">{{c.brand}}</button>
       <button class="star-brand" :disabled="busy" :title="c.watched?'取消关注':'关注品牌'" :aria-label="(c.watched?'取消关注':'关注')+c.brand" :aria-pressed="c.watched" @click="save({key:c.key,watch:!c.watched})">{{c.watched?"★":"☆"}}</button>
       <span v-if="c.blocked||c.condition" class="deal-limited">{{c.blocked||c.condition}}</span>
      </div>
      <button v-if="c.matches.length" class="deal-tie" @click="qual=c">{{c.matches[0].label}} · {{c.matches[0].name}} × {{c.matches[0].qty}} {{c.matches.length>1?'等 '+c.matches.length+' 项':''}}</button>
      <small v-else>{{c.categories.join(" / ")||c.name}}</small>
      <small :class="{warn:c.expiring}">{{c.end.slice(5,10).replace('-',' 月 ')}} 日 {{c.end.slice(11,16)}} 截止{{c.expiring?" · 即将到期":""}}</small>
     </div>
     <div class="deal-controls">
      <template v-if="c.mark==='held'"><b class="good">✓ 已领</b><button class="link" :disabled="busy" @click="mark(c,'used')">标为已用</button></template>
      <template v-else-if="c.mark==='public'"><button class="btn btn-sm" :disabled="!!c.blocked||busy" @click="mark(c,'held')">{{c.blocked?"不可抵扣":"标为已领"}}</button><button class="link minor-action" :disabled="busy" @click="mark(c,'ignore')">忽略</button></template>
      <template v-else><small>{{labels[c.mark]}}</small><button class="link" :disabled="busy" @click="mark(c,'public')">恢复</button></template>
     </div>
    </article>
    <div v-if="!items.length" class="market-empty">
     <svg class="ic"><use href="#i-ticket"/></svg>
     <b>{{!board.fetchedAt?"还没有公开活动记录":q||filter==='watch'?"没有符合条件的券":tab==="held"?"暂无已领券":tab==="matches"?"当前没有匹配的品牌券":"这里暂时没有券"}}</b>
     <button v-if="!board.fetchedAt" class="link" @click="load('force')" :disabled="busy">读取立创公开活动</button>
     <button v-else-if="!q&&filter==='all'&&tab!=='all'" class="link" @click="tab='all';q='';filter='all'">浏览全部品牌券 →</button>
    </div>
    <div v-if="results.length>per" class="actions deal-nav"><small>{{page}} / {{Math.ceil(results.length/per)}} 页</small><button class="btn btn-sm" :disabled="page===1" @click="page--; $el.scrollIntoView()">上一页</button><button class="btn btn-sm" :disabled="page*per>=results.length" @click="page++; $el.scrollIntoView()">下一页</button></div>
   </div>
   <aside class="estimate-sheet">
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
       <div>{{sourceLabel}} <b>{{money(quote.subtotalCents)}}</b></div>
       <div>已领抵扣 · {{quote.applied.length}} 张 <b class="good">−{{money(quote.discountCents)}}</b></div>
       <div class="receipt-total">{{quote.complete?"预计实付":"可核行小计"}} <b>{{money(quote.payCents)}}</b></div>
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
       <details><summary>实购量与价格 · {{quote.lines.length}} 行</summary><p v-for="line in quote.lines" :key="line.code" class="line-detail"><strong>{{line.code}} · {{money(line.amountCents)}}</strong><span>需求 {{line.requested}} · 实购 {{line.actual}} · 起购 {{line.minimum}}</span><small>{{line.entered?'手填小计':line.quotedAt.slice(0,10)+' 报价'}}{{line.excluded?' · 不计券':''}} {{line.review.join('、')}}</small></p></details>
       <p v-for="x in quote.applied" :key="x.key" class="good">{{x.brand}} 已计入 {{money(x.savingCents)}}<small>计券 {{money(x.subtotalCents)}} · 超门槛 {{money(x.marginCents)}}</small></p>
       <p class="line-detail" v-for="x of quote.opportunities.filter(i=>i.gapCents||i.mark!=='held').slice(0,5)" :key="x.key"><strong>{{x.brand}} · {{shortMoney(x.faceCents)}} 券</strong><span>{{x.mark==="held"?"已领":"未确认持券"}} · {{x.gapCents?'离门槛还差 '+money(x.gapCents):'已达金额条件'}}</span><small v-if="!x.gapCents&&x.simulatedGapCents" class="warn">再降 {{quote.dropPercent}}% 后差 {{money(x.simulatedGapCents)}}</small></p>
       <p v-if="quote.topups.length" class="hint">以下每项单独比较，不叠加。</p>
       <p v-for="x in quote.topups" :key="x.key+x.code" class="line-detail"><strong>{{x.code}} 再买 {{number(x.extraQty)}} 件</strong><span>实购 {{number(x.actual)}} 件，预计少付 {{money(x.reduceCents)}}，改量后请重新核价</span><span class="warn" v-if="!x.reachesShippingAmount">加量后还需比较运费</span></p>
      </div>
      <div class="warn" v-for="(x,i) in quote.issues" :key="i">{{x.code||'第 '+x.line+' 行'}} · {{x.error}}</div>
     </template>
     <p v-else class="hint">{{state.cart.length}} 行待核，请先为清单选择立创编码。</p>
     <button class="btn wide-action" @click="price" :disabled="busy||loading">重新试算</button>
    </div>
    <button class="ask-codex" @click="go('assistant')"><svg class="ic"><use href="#i-spark"/></svg>查看备料建议 <span>→</span></button>
    <small class="deal-foot">只计算已确认持有的有效券。同一品牌取一张，每单最多五张。不会自动加购。</small>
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
 <Modal v-if="qual" @close="qual=null">
   <h3>{{qual.name}}</h3><p>{{qual.brand}} · 满 {{shortMoney(qual.threshold)}} 减 {{shortMoney(qual.amount)}}</p>
   <p class="hint">{{stamp(qual.start)}} 至 {{stamp(qual.end)}}（北京时间）</p>
   <p>{{qual.categories.join('、')||'品牌商品'}} · {{qual.blocked||qual.condition||'以商城结算条件为准'}}</p>
   <p class="hint">本机状态为{{labels[qual.mark]}}。这里只检查品牌，具体商品与账号资格仍需核实。</p>
   <div v-for="(m,i) in qual.matches" :key="i" class="plan-entry">{{m.name}} × {{m.qty}} <small>{{m.label}}</small></div>
   <div v-if="row(qual).length" class="actions"><button class="link" @click="go('assistant');qual=null">核对这些需求 →</button></div>
   <div class="modal-actions"><button class="btn" @click="qual=null">关闭</button><button class="btn" v-if="qual.mark==='held'" @click="mark(qual,'public')">撤销已领</button><button class="btn btn-blue" @click="center">打开领券中心</button></div>
 </Modal>
</section>
</template>
