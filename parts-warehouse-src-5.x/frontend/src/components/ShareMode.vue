<script setup>
const temporary=defineModel({type:Boolean,default:false})
defineProps({pickup:Boolean,disabled:Boolean})
</script>
<template>
 <div class="share-mode">
  <label><input type="checkbox" v-model="temporary" aria-label="用完归还" :disabled="disabled"><span>用完归还</span><small>可选</small></label>
  <p aria-live="polite">{{temporary?'收到后暂时使用，用完再交还给好友。':pickup?'默认直接共享，登记后即完成。':'默认直接共享，确认收到即完成。'}}</p>
 </div>
</template>
<style scoped>
.share-mode{padding:12px 14px;border-radius:10px;background:var(--surface-2,#eef5f1);border:1px solid var(--border,#cddfd7);line-height:1.5}
.share-mode label{display:flex;align-items:center;gap:9px;cursor:pointer;font-size:14px;font-weight:600;margin:0}
.share-mode input[type=checkbox]{flex:none;min-height:0;width:17px;height:17px;min-width:17px;padding:0;margin:0;accent-color:var(--accent,#096f5d)}
.share-mode small{font-weight:400;color:var(--text-3,#556865);font-size:12px}
.share-mode p{font-size:13px;margin:5px 0 0 26px;line-height:1.6;color:var(--text-2,#365d54)}
</style>
