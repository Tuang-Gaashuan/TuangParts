<script setup>
import {computed,ref} from "vue"
import {post} from "../api.js"
import {money,shortMoney} from "../market.js"
import Checkout from "./Checkout.vue"
const props=defineProps({plan:{type:Object,required:true}})
const risk=computed(()=>props.plan.risk)
const atRisk=computed(()=>risk.value?.scenarios.filter(x=>x.lostCouponIds.length).length)
const selected=ref(null),opening=ref(""),err=ref(""),checks=ref(Object.create(null))
// 同一券号的活动条件变化后，key 后缀会变。旧快照取前缀，保留长券号精度。
const couponId=c=>String(c.couponId||c.key?.split("-")[0]||"").replace(/^0+(?=\d)/,"")
function conflictsFor(batchId,quote){
 const others=new Set()
 for(const b of risk.value.batches){
   if(b.id===batchId)continue
   for(const c of checks.value[b.id]?.applied||[])others.add(couponId(c))
 }
 return (quote?.applied||[]).filter(c=>couponId(c)&&others.has(couponId(c)))
   .map(c=>c.name||c.brand||couponId(c))
}
const conflicts=computed(()=>Object.fromEntries((risk.value?.batches||[])
 .map(b=>[b.id,conflictsFor(b.id,checks.value[b.id])]).filter(([,names])=>names.length)))
const repeated=computed(()=>Object.keys(conflicts.value).length)
async function reconcile(batch){
 if(opening.value)return
 opening.value=batch.id;err.value=""
 const items=props.plan.items.filter(x=>x.batchId===batch.id).map(x=>({code:x.code,qty:x.actualQuantity}))
 try{
   const prev=checks.value[batch.id]
   const observed=prev?.lines?.filter(x=>x.entered).map(x=>({code:x.code,qty:x.actual,amountCents:x.amountCents,excluded:x.excluded}))
   const d=await post("/api/market/estimate",{batch:items,observed,dropPercent:prev?.dropPercent},{quiet:true})
   selected.value={items,batch,initial:d.quote}
 }catch(e){err.value=e.message}
 finally{opening.value=""}
}
</script>
<template>
<details class="studio-risk" v-if="risk?.batches?.length" :open="!!atRisk">
 <summary :class="{warn:atRisk||repeated}">{{risk.batches.length}} 批{{repeated?'中有 '+repeated+' 批重复用券':atRisk?' · 降价可能失券':' · 降价与用券核对'}} · 工作台参考 {{money(risk.quotedCents)}}，无券 {{money(risk.noCouponCents)}}</summary>
 <p class="hint">工作台参考价可能与 BOM 折后价不同。按批核价优先用 BOM 折后价，只计本机已领的有效券。</p>
 <p v-if="repeated" role="alert" class="warn">请为每张券保留一个使用批次，其余批次勾选对应商品的「不计券」后重新核价。</p>
 <p v-if="risk.warning" class="warn">{{risk.warning}}</p>
 <p v-if="!risk.withinBindingLimit||!risk.reachesShippingAmount" class="warn">{{!risk.withinBindingLimit?'超过工作台的绑定订单上限。':''}}{{!risk.reachesShippingAmount?'没有单批券后达到 9.90 元，请复核运费。':''}}</p>
 <div class="studio-batch-check" v-for="b in risk.batches" :key="b.id">
  <div>
   <b :class="{warn:conflicts[b.id]}">{{b.name}} · 工作台模拟 {{money(b.payCents)}}</b>
   <small v-for="c in b.margins" :key="c.couponId">{{c.brand}} · {{shortMoney(c.discountCents)}} 券，计券 {{money(c.eligibleCents)}} / 满 {{money(c.thresholdCents)}}，余 {{money(c.marginCents)}}</small>
   <template v-if="conflicts[b.id]">
    <small class="warn" v-for="(name,i) in conflicts[b.id]" :key="i">{{name}} · 这张券也出现在其他批次，只能抵扣一次。</small>
    <small>本机券前小计 {{money(checks[b.id].subtotalCents)}} · 填入 {{checks[b.id].enteredCount}} / {{checks[b.id].lines.length}} 行</small>
   </template>
   <small class="good" v-else-if="checks[b.id]">按本机已领券 {{money(checks[b.id].payCents)}} · 填入 {{checks[b.id].enteredCount}} / {{checks[b.id].lines.length}} 行</small>
   <small v-for="s in risk.scenarios.filter(s=>s.shortfalls.some(a=>a.batchId===b.id))" :key="s.dropPercent" class="warn">降 {{s.dropPercent}}% 后，{{s.shortfalls.filter(x=>x.batchId===b.id).map(x=>x.brand+' 差 '+money(x.gapCents)).join('、')}}</small>
  </div>
  <button class="btn btn-sm" :disabled="!!opening" @click="reconcile(b)">{{opening===b.id?'核价中…':'核对本批折后价'}}</button>
 </div>
 <p class="hint" v-if="risk.scenarios.length">工作台原方案的降价模拟合计</p>
 <div v-if="risk.scenarios.length" class="actions"><span v-for="s in risk.scenarios" :key="s.dropPercent" :class="s.lostCouponIds.length?'warn':''">降 {{s.dropPercent}}% → {{money(s.payCents)}}{{s.lostCouponIds.length?'（失效 '+s.lostCouponIds.length+' 张）':''}}</span></div>
 <p v-if="err" class="bad">{{err}}</p>
</details>
<Checkout v-if="selected" :title="selected.batch.name+' · 工作台快照'" :initial="selected.initial" :batch="selected.items"
 :coupon-conflicts="q=>conflictsFor(selected.batch.id,q)" @apply="q=>checks[selected.batch.id]=q" @close="selected=null"/>
</template>
<style scoped>
.studio-risk { overflow-wrap:anywhere }
</style>
