<script setup>
import { computed, ref } from "vue"
import { money } from "../../market.js"
import Modal from "../../components/Modal.vue"
import Checkout from "../../components/Checkout.vue"

const review = defineModel({ type:Object, required:true })
const autoTopup = defineModel("autoTopup", {type:Boolean})
defineProps({busy:String})
const emit = defineEmits(["covered","topup","submit","close"])
const verifyCost = ref(false)
const reviewTest=computed(()=>review.value?.quote?.scenarios?.find(x=>x.dropPercent===review.value.quote.dropPercent));
const reviewLines=computed(()=>review.value?.quote?.lines.map(x=>({code:x.code,qty:x.actual})));
const reviewTopup=computed(()=>{
 const q=review.value?.quote;
 if(!q)return null;
 if(q.replan?.changes?.length){
  return {
   label:`自动配单预计少付 ${money(q.replan.reduceCents)}`,
   summary:q.replan.changes.map(c=>`${c.code} +${c.extraQty} 件（→ ${c.actual}）`).join("、"),
   changes:q.replan.changes,
   note:`预计少付 ${money(q.replan.reduceCents)}，采纳后将重新核对采购方案。`
  };
 }
 const first=q.topups?.[0];
 if(first){
  return {
   label:`凑单预计少付 ${money(first.reduceCents)}${q.topups.length>1?`（另有 ${q.topups.length-1} 项备选）`:""}`,
   summary:`${first.code} +${first.extraQty} 件（→ ${first.actual}）${first.kind==='tier'?' · 阶梯价':''}`,
   changes:[{code:first.code,actual:first.actual,extraQty:first.extraQty}],
   note:`预计少付 ${money(first.reduceCents)}，采纳后将重新核对采购方案。`
  };
 }
 return null;
});
const reviewCombos=computed(()=>review.value?.quote?.brandCombos||[]);
const canReviewCoveredOnly=computed(()=>{
 const r=review.value;
 if(!r?.blocked||!r.missingCodes?.length||!(r.covered>0))return false;
 const missing=new Set(r.missingCodes.map(c=>String(c||"").trim().toUpperCase()));
 return r.lines.filter(x=>!missing.has(String(x.code||"").trim().toUpperCase())).every(x=>x.rank<2);
});
</script>

<template>
  <Modal wide @close="!busy&&emit('close')">
    <div class="row-title"><h3>核对采购方案</h3><span class="tag">{{review.distinct}} 种料号</span></div>
    <div v-if="review.missingCodes?.length" role="alert" class="notice review-missing">
     <span>工作台仅匹配 {{review.covered}} / {{review.distinct}} 种料号，{{review.missingCodes.length}} 种待补全。请查看下方逐行原因。</span>
     <button v-if="canReviewCoveredOnly" class="btn btn-sm btn-blue" :disabled="!!busy" @click="emit('covered')">仅核对已覆盖的 {{review.covered}} 项</button>
    </div>
    <p class="hint">方案「{{review.payload.name}}」按相同编码合计配单量。请核对型号、规格和封装。</p>
    <div class="pick-list review-list">
      <div v-for="(it,i) in review.lines" :key="i" class="line">
        <div class="spacer"><b>{{it.need||it.code}} × {{it.qty}} → {{it.model}}</b>
          <small>{{[it.code,it.package,it.brand,it.name].filter(Boolean).join(" · ")}}</small>
          <small :class="it.rank===2?'bad':it.rank===1?'warn':'good'">{{it.note}}</small>
        </div>
        <div>{{it.planned==null?"无法估算":"预计配 "+it.planned+" 件"}}<small>起购 {{it.minBuy||"未知"}} · 倍数 {{it.quantityMultiple||"—"}}</small></div>
      </div>
    </div>
    <section class="review-cost" v-if="review.quote?.complete">
     <div v-if="reviewTopup" class="review-topup">
      <div><b>{{reviewTopup.label}}</b><small>{{reviewTopup.summary}}</small></div>
      <button class="btn btn-sm btn-blue" :disabled="!!busy" @click="emit('topup',reviewTopup)">采纳补量并重核</button>
     </div>
     <div v-for="combo in reviewCombos" :key="'rcombo-'+combo.key" class="review-topup">
      <div><b>{{combo.brand}} 联合凑单预计少付 {{money(combo.reduceCents)}}</b><small>{{combo.coupon}} · {{combo.changes.map(c=>`${c.code} +${c.extraQty}`).join('、')}}</small></div>
      <button class="btn btn-sm btn-blue" :disabled="!!busy" @click="emit('topup',combo)">采纳组合补量并重核</button>
     </div>
     <div class="actions"><b>按本机已领券估计 {{money(review.quote.payCents)}}</b><span class="spacer"></span><button class="link" @click="verifyCost=true" :disabled="!!busy">核对商城折后价</button></div>
     <p v-if="review.quote.lines.some(x=>x.bomEstimate&&!x.entered)" class="hint">BOM 折后估价按实购量计算。工作台普通项目按阶梯原价显示，金额可能不同。</p>
     <p v-if="review.quote.enteredCount" class="hint">已填 {{review.quote.enteredCount}} 行折后券前价。工作台仍按历史报价生成方案。</p>
     <p v-else-if="!review.quote.applied.length" class="hint">未计入可抵扣券。请在「立创领券」核实持券情况。</p>
     <p class="warn" v-if="reviewTest?.lost.length">未填行再降 {{reviewTest.dropPercent}}% 将失去 {{reviewTest.lost.length}} 张原券，预计要付 {{money(reviewTest.payCents)}}。点上方核价可看差额。</p>
     <p v-for="x in review.quote.lost" :key="x.key" class="warn">{{x.name}}{{x.reason}}，差 {{money(x.gapCents)}}</p>
    </section>
    <details v-if="review.quote?.issues?.length" class="hint">
      <summary>{{review.quote.issues.length}} 项报价待核</summary>
      <p v-for="(issue,i) in review.quote.issues" :key="i">{{issue.code}} · {{issue.error}}</p>
    </details>
    <p v-if="review.blocked" class="notice bad">{{review.missingCodes?.length?'存在未匹配的料号':'有明确冲突或未知起购量'}}，请返回修改料号后再提交。</p>
    <p v-else class="notice">使用历史报价。你仍需在 PartsStudio 确认方案，生成方案不会下单或增加库存。</p>
    <label class="inline review-autotopup"><input type="checkbox" v-model="autoTopup" :disabled="!!busy||review.blocked"><span>提交时在 PartsStudio 内按本机已领券运行自动凑券预览</span></label>
    <div class="modal-actions"><button class="btn" :disabled="!!busy" @click="emit('close')">返回修改</button>
      <button class="btn btn-blue" :disabled="!!busy||review.blocked" @click="emit('submit')">{{busy?"正在生成方案…":"生成待确认方案"}}</button></div>
  </Modal>
  <Checkout v-if="verifyCost&&review?.quote" :initial="review.quote" :batch="reviewLines" title="提交前核对" @apply="q=>review.quote=q" @close="verifyCost=false"/>
</template>
<style scoped>
.review-topup {display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-bottom:10px; padding:10px 12px; border:1px solid var(--positive); border-radius:8px; background:var(--positive-soft)}
.review-topup b {display:block; color:var(--positive)}
.review-topup small {display:block; color:var(--text-2); margin-top:2px}
.review-missing {display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap}
.review-autotopup {margin-top:10px; font-size:var(--fs-sm); color:var(--text-2); cursor:pointer}
</style>
