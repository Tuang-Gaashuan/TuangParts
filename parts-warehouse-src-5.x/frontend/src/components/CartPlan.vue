<script setup>
import { money } from "../market.js"

defineProps({ plan: { type: Object, required: true }, busy: Boolean, canApply: Boolean })
defineEmits(["preview", "apply"])
</script>

<template>
  <section class="cart-plan" aria-label="自动配单">
    <header>
      <b>补量后预计少付 {{ money(plan.reduceCents) }}</b>
      <span>自动配单</span>
    </header>
    <div class="plan-line" v-for="line in plan.changes" :key="line.code">
      <b>{{ line.code }}</b>
      <span>{{ line.before }} → <strong>{{ line.actual }}</strong> 件</span>
      <strong>+{{ line.extraQty }}</strong>
    </div>
    <p>多买 {{ money(plan.addCents) }} · 合计抵扣 {{ money(plan.discountCents) }} · 券后 {{ money(plan.payCents) }}</p>
    <small v-for="c in plan.coupons" :key="c.key">{{ c.brand }} 满 {{ money(c.thresholdCents) }}，{{ c.marginCents ? '多出 ' + money(c.marginCents) : '刚好达标，留意再降价' }}</small>
    <small v-if="!plan.reachesShippingAmount" class="warn">补量后券后不足 ¥9.90，请先比较运费。</small>
    <small>按当前折后比例和历史阶梯推算。请在商城自行改量，等折扣更新后复核。</small>
    <div class="plan-actions">
      <button v-if="canApply" class="btn btn-sm btn-blue" :disabled="busy" @click="$emit('apply')">应用补量到采购清单</button>
      <button class="btn btn-sm" :disabled="busy" @click="$emit('preview')">按新数量复核</button>
    </div>
  </section>
</template>

<style scoped>
.cart-plan { margin: 13px 0; border-block: 2px solid var(--positive); padding-block: 12px }
header, .plan-line { display: flex; align-items: baseline; flex-wrap: wrap; gap: 3px 10px }
header { justify-content: space-between; color: var(--positive); margin-bottom: 8px }
header b { font-size: calc(17px * var(--scale)) }
header span { font-size: var(--fs-xs) }
.plan-line { padding: 5px 0; border-bottom: var(--bd) }
.plan-line span { margin-left: auto }
.plan-line > strong { color: var(--positive); text-align: right; min-width: 3em }
.plan-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px }
</style>
