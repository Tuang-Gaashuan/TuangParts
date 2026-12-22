<script setup>
import {computed,ref} from "vue"
import {post} from "../api.js"
import {money,shortMoney} from "../market.js"
import Checkout from "./Checkout.vue"
const props=defineProps({plan:{type:Object,required:true}})
const risk=computed(()=>props.plan.risk)
const atRisk=computed(()=>risk.value?.scenarios.filter(x=>x.lostCouponIds.length).length)
const selected=ref(null),opening=ref(""),err=ref(""),checks=ref({})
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
 <summary :class="atRisk?'warn':''">{{atRisk?"降价可能失券":"降价与用券核对"}} · {{risk.batches.length}} 批，工作台报价 {{money(risk.quotedCents)}}，无券 {{money(risk.noCouponCents)}}</summary>
 <p class="hint">工作台按原方案中的券模拟，尚未核实实际持券。按批核价只用你在「立创领券」标为已领的有效券，结果独立，勿将同一张券重复使用。</p>
 <p v-if="!risk.withinBindingLimit||!risk.reachesShippingAmount" class="warn">{{!risk.withinBindingLimit?'超过工作台的绑定订单上限。':''}}{{!risk.reachesShippingAmount?'没有单批券后达到 9.90 元，请复核运费。':''}}</p>
 <div class="studio-batch-check" v-for="b in risk.batches" :key="b.id">
  <div>
   <b>{{b.name}} · 预估 {{money(b.payCents)}}</b>
   <small v-for="c in b.margins" :key="c.couponId">{{c.brand}} · {{shortMoney(c.discountCents)}} 券，计券 {{money(c.eligibleCents)}} / 满 {{money(c.thresholdCents)}}，余 {{money(c.marginCents)}}</small>
   <small class="good" v-if="checks[b.id]">按本机已领券 {{money(checks[b.id].payCents)}} · 填入 {{checks[b.id].enteredCount}} / {{checks[b.id].lines.length}} 行</small>
   <small v-for="s in risk.scenarios.filter(s=>s.shortfalls.some(a=>a.batchId===b.id))" :key="s.dropPercent" class="warn">降 {{s.dropPercent}}% 后，{{s.shortfalls.filter(x=>x.batchId===b.id).map(x=>x.brand+' 差 '+money(x.gapCents)).join('、')}}</small>
  </div>
  <button class="btn btn-sm" :disabled="!!opening" @click="reconcile(b)">{{opening===b.id?'核价中…':'核对本批折后价'}}</button>
 </div>
 <p class="hint">各批分别计券后的商品合计</p>
 <div class="actions"><span v-for="s in risk.scenarios" :key="s.dropPercent" :class="s.lostCouponIds.length?'warn':''">降 {{s.dropPercent}}% → {{money(s.payCents)}}{{s.lostCouponIds.length?'（失效 '+s.lostCouponIds.length+' 张）':''}}</span></div>
 <p v-if="err" class="bad">{{err}}</p>
</details>
<Checkout v-if="selected" :title="selected.batch.name+' · 工作台快照'" :initial="selected.initial" :batch="selected.items" @apply="q=>checks[selected.batch.id]=q" @close="selected=null"/>
</template>
