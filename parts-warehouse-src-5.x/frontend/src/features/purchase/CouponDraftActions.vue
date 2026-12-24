<script setup>
defineProps({ count:{type:Number, required:true}, pending:Boolean, error:String, outdated:Boolean, invalid:Boolean })
defineEmits(["undo", "apply"])
</script>

<template>
  <div class="coupon-draft" :aria-busy="pending">
    <span v-if="error" class="draft-error" role="alert">{{error}}</span>
    <span v-else-if="pending" role="status">正在复核购量和抵扣…</span>
    <span v-else role="status">已改 {{count}} 项，{{outdated ? "将按当前套数一起计算。" : "金额和数量仍为上次结果。"}}</span>
    <button type="button" class="btn btn-sm" :disabled="pending" @click="$emit('undo')">撤销修改</button>
    <button type="button" class="btn btn-sm btn-blue" :disabled="pending || invalid" @click="$emit('apply')">{{pending ? "计算中…" : "应用并计算"}}</button>
  </div>
</template>

<style scoped>
.coupon-draft {display:flex; align-items:center; flex-wrap:wrap; gap:6px 10px; flex:1 1 340px; min-width:0}
.coupon-draft span {flex:1 1 180px; min-width:0; font-size:var(--fs-sm); color:var(--ink); overflow-wrap:anywhere}
.coupon-draft .draft-error {color:var(--warn)}
@media (max-width:560px) {
  .coupon-draft {flex-basis:100%}
  .coupon-draft span {flex-basis:100%; font-size:var(--fs-xs)}
  .coupon-draft .btn {flex:1 1 auto}
}
</style>
