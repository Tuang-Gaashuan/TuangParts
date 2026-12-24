<script setup>
import { computed, onActivated, onDeactivated, ref, watch } from "vue"
import { DESKTOP } from "../../api.js"
import { state, go } from "../../state.js"
import { applyTopupToCart, number } from "../../flows.js"
import { money, purchaseTotals, topupRisk, startStudio } from "../../market.js"
import PricedBatch from "../../components/PricedBatch.vue"

const props = defineProps({
  counts:{type:Object,required:true}, quote:Object, loading:Boolean, entered:Boolean,
  issue:String, sourceLabel:String, busy:Boolean
})
const emit = defineEmits(["price","reset","checkout"])
const expanded = ref(false), estimateSheet = ref(null), active = ref(true)
onActivated(() => { active.value = true })
onDeactivated(() => { active.value = false })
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
watch(() => active.value && estimateSheet.value,(el,_,cleanup)=>{
 if(!el||typeof ResizeObserver==="undefined")return
 const observer=new ResizeObserver(([entry])=>{
   const height=entry.borderBoxSize?.[0]?.blockSize??el.offsetHeight
   if(height)el.style.setProperty("--sheet-height",Math.ceil(height)+"px")
 })
 observer.observe(el)
 cleanup(()=>observer.disconnect())
})
const scenario=computed(()=>props.quote?.scenarios?.find(x=>x.dropPercent===props.quote.dropPercent))
const issueGroups=computed(()=>{
 const groups=new Map()
 for(const {error,code,line} of props.quote?.issues||[]){
  if(!groups.has(error))groups.set(error,[])
  groups.get(error).push(code||"第 "+line+" 行")
 }
 return [...groups].sort((a,b)=>b[1].length-a[1].length)
})
const visiblePay=computed(()=>props.quote?.lines?.length)
const totals=computed(()=>purchaseTotals(props.quote?.lines))
const isHighExtra=row=>(row.extra||0)>=50||((row.requested||0)>0&&(row.extra||0)>=row.requested*3)
const sortedQuoteLines=computed(()=>[...(props.quote?.lines||[])].sort((a,b)=>(b.extra||0)-(a.extra||0)))
const brandCombos=computed(()=>props.quote?.brandCombos||[])

// 采纳补量后由 cartVersion 触发一次活动重读和核价，避免两条路径重复试算。
function adoptTopup(x) {
  return applyTopupToCart(
    [{code:x.code,actual:x.actual,extraQty:x.extraQty}],
    {note:`预计少付 ${money(x.reduceCents)}，改量后请重新核价。`}
  )
}
function adoptCombo(combo) {
  if (!combo?.changes?.length) return
  return applyTopupToCart(combo.changes, {note:`${combo.coupon} · 预计净省 ${money(combo.reduceCents)}`})
}
async function retry() { if (await startStudio()) emit("price") }
</script>

<template>
  <aside ref="estimateSheet" class="estimate-sheet" :class="{collapsible:state.cart.length,expanded}">
   <button v-if="state.cart.length" class="estimate-toggle" :aria-expanded="expanded" aria-controls="estimate-details" @click="expanded=!expanded">
    <span v-if="loading">正在核价…</span>
    <span v-else-if="quote&&visiblePay">{{sourceLabel}} · {{quote.complete?'预计券后':'已核行'}} <b>{{money(quote.payCents)}}</b></span>
    <span v-else>{{issue?'暂时无法核价':'本单待核价'}}</span>
    <span>{{expanded?"收起":"展开试算"}} <svg class="ic ic-sm"><use href="#i-chevron-down"/></svg></span>
   </button>
   <div id="estimate-details">
   <div class="agenda-head"><h2>本单试算</h2><button class="link" @click="go('purchase')">采购清单 →</button></div>
   <template v-if="!state.cart.length">
     <p class="invoice-intro">还没选料号</p><p class="hint">先把确实要买的物料加入清单，再按起购量和阶梯价算一遍。</p>
     <button class="plan-entry" @click="go('boms')">项目缺料 <b>{{counts.bom||0}} 行 ↗</b></button>
     <button class="plan-entry" @click="go('lowstock')">补货建议 <b>{{counts.low||0}} 行 ↗</b></button>
   </template>
   <div v-else>
    <p v-if="loading" class="hint">核对起购量和历史报价…</p>
    <div v-else-if="issue"><p class="warn">{{issue}}</p><button v-if="entered" class="link" @click="emit('reset')">清除手填价重试</button><button v-if="DESKTOP" class="link" @click="retry">启动 PartsStudio 并重试</button></div>
    <template v-else-if="quote">
     <div v-if="visiblePay" class="receipt-breakdown">
      <div>{{quote.complete?sourceLabel:'已核商品小计'}} <b>{{money(quote.subtotalCents)}}</b></div>
      <div>已领抵扣 · {{quote.applied.length}} 张 <b class="good">−{{money(quote.discountCents)}}</b></div>
      <div class="receipt-total">{{quote.complete?"预计实付":"已核商品券后"}} <b>{{money(quote.payCents)}}</b></div>
      <p v-if="totals.extra" class="line-detail"><span>已核需求 {{number(totals.requested)}} 件 · 实购 {{number(totals.actual)}} 件</span><span class="warn">按起购量和倍数多购 {{number(totals.extra)}} 件</span></p>
      <p class="hint">{{quote.reachesShippingAmount?'已达 9.90 元金额条件，需核实免邮资格。':quote.complete?'未达 9.90 元金额条件。':'清单不完整，暂不判断免邮。'}}未含运费。</p>
      <p v-if="!quote.complete&&visiblePay" class="hint partial-guide">仅 {{quote.lines.length}} 项在离线商品库内，其余 {{quote.issues.length}} 项待联网核价或补码。</p>
      <section v-if="quote.complete" class="threshold-check">
       <p v-if="quote.priceSource==='mixed'" class="warn">还有 {{quote.lines.length-quote.enteredCount}} 行按历史价。</p>
       <p v-if="quote.enteredCount">较历史券后 {{money(quote.historical.payCents)}} <b :class="quote.payChangeCents>0?'warn':'good'">{{quote.payChangeCents===0?'持平':(quote.payChangeCents>0?'多付 ':'少付 ')+money(Math.abs(quote.payChangeCents))}}</b></p>
       <p v-for="c in quote.lost" :key="c.key" class="warn">{{c.name}}{{c.reason}}<template v-if="c.gapCents">，差 {{money(c.gapCents)}}</template></p>
       <p v-if="scenario?.lost.length" class="warn">再降 {{scenario.dropPercent}}% 会少用 {{scenario.lost.length}} 张原券，预计实付 {{money(scenario.payCents)}}。</p>
       <p v-else-if="scenario?.shippingAtRisk" class="warn">再降 {{scenario.dropPercent}}% 将低于 9.90 元。</p>
       <p v-else-if="scenario&&quote.applied.length">未填行再降 {{scenario.dropPercent}}% 仍满足用券门槛。</p>
       <button class="btn btn-blue" @click="emit('checkout')">核对商城折后价</button>
       <button class="link" v-if="quote.enteredCount" @click="emit('reset')">恢复历史价</button>
      </section>
      <details><summary @click="expandPrices">实购量与价格 · {{quote.lines.length}} 行</summary><p v-for="line in sortedQuoteLines" :key="line.code" class="line-detail"><strong>{{line.code}} · {{money(line.amountCents)}}</strong><span>需求 {{line.requested}} · 实购 {{line.actual}} · 起购 {{line.minimum}}<template v-if="isHighExtra(line)"> · <b class="warn">高起购 · 多购 {{number(line.extra)}} 件</b></template></span><small>{{line.entered?'手填小计':line.quotedAt.slice(0,10)+(line.bomEstimate?' BOM 折后估价':' 报价')}}{{line.excluded?' · 不计券':''}} {{line.review.join('、')}}</small></p></details>
      <p v-for="x in quote.applied" :key="x.key" class="good">{{x.brand}} 已计入 {{money(x.savingCents)}}<small>计券 {{money(x.subtotalCents)}} · 超门槛 {{money(x.marginCents)}}</small></p>
      <p v-if="quote.topups.length" class="hint">以下每项单独比较，不叠加。</p>
      <p v-for="x in quote.topups" :key="x.key+x.code" class="line-detail">
       <span class="topup-line-head"><strong>{{x.code}} 再买 {{number(x.extraQty)}} 件{{x.kind==='tier'?' · 阶梯价':''}}</strong><button class="link" :disabled="busy||loading" @click="adoptTopup(x)">采纳补量</button></span>
       <span>实购 {{number(x.actual)}} 件，预计少付 {{money(x.reduceCents)}}，改量后请重新核价</span>
       <span class="warn" v-if="x.priceRisk||x.simulatedGapCents">{{topupRisk(x,quote.dropPercent)}}</span>
       <span class="warn" v-if="x.lost?.length">少用 {{x.lost.length}} 张原券</span>
       <span class="warn" v-if="!x.reachesShippingAmount">加量后还需比较运费</span>
      </p>
      <p v-if="brandCombos.length" class="hint">同品牌多行联合凑单：</p>
      <p v-for="combo in brandCombos" :key="'combo-'+combo.key" class="line-detail">
       <span class="topup-line-head"><strong>{{combo.brand}} 联合凑单 · {{combo.changes.length}} 行共加 {{number(combo.extraQty)}} 件</strong><button class="link" :disabled="busy||loading" @click="adoptCombo(combo)">采纳组合补量</button></span>
       <span>{{combo.coupon}} · 预计少付 {{money(combo.reduceCents)}}（券后 {{money(combo.payCents)}}）</span>
       <small>{{combo.changes.map(c=>`${c.code} +${c.extraQty}`).join('、')}}</small>
       <span class="warn" v-if="combo.shippingAtRisk">加量后还需比较运费</span>
      </p>
     </div>
     <details v-if="quote.issues.length" class="quote-issues">
      <summary @click="expandPrices">{{quote.issues.length}} 项待核，未计入金额</summary>
      <p v-for="[reason,codes] in issueGroups" :key="reason">{{reason}} · {{codes.length}} 项<small>{{codes.join('、')}}</small></p>
     </details>
    </template>
    <p v-else class="hint">{{state.cart.length}} 行待核，请先为清单选择立创编码。</p>
    <button v-if="!loading && !issue && !quote?.complete" class="btn btn-blue go-purchase"
      @click="go('purchase',{openWorkflow:true})">智能配单（联网核价）</button>
    <div class="price-actions">
     <button class="btn" @click="emit('price')" :disabled="busy||loading">重新试算</button>
     <PricedBatch :disabled="busy||loading"/>
    </div>
    <button v-if="quote&&quote.complete" class="btn btn-blue go-purchase" @click="go('purchase')">去采购页提交 PartsStudio →</button>
   </div>
   <button class="ask-codex" @click="go('assistant')"><svg class="ic"><use href="#i-spark"/></svg>查看备料建议 <span>→</span></button>
   <small class="deal-foot">只计算已确认持有的有效券。同一品牌取一张，每单最多五张。不会自动加购。</small>
   </div>
  </aside>
</template>
