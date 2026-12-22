<script setup>
import {computed,ref} from 'vue'
import {modeName} from '../shareTerms.js'
const props=defineProps({records:{type:Array,default:()=>[]},busy:Boolean})
defineEmits(['read'])
const rows=computed(()=>props.records.filter(r=>r.unread))
const expanded=ref(false)
const when=stamp=>new Date(stamp*1000).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false})
</script>
<template>
  <section class="pickup-feed" v-if="rows.length" aria-label="好友领用提醒" aria-live="polite">
    <div class="feed-title"><strong>好友领用 · {{rows.length}}</strong>
      <button type="button" :disabled="busy" @click="$emit('read',rows.slice(0,500).map(x=>x.id))">{{rows.length>500?'标记前 500 条已读':'知道了'}}</button>
    </div>
    <div v-for="r in rows.slice(0,expanded?500:3)" :key="r.id" class="feed-row">
      <span><b>{{r.borrower_name}}</b> 领用了 <b>{{r.name}} × {{r.qty}}</b>
        <small>{{[r.brand,r.package,r.spec].filter(Boolean).join(' · ')}} {{r.note?'· '+r.note:''}}</small>
      </span>
      <span>{{modeName(r)}}<small>{{when(r.created)}}</small></span>
    </div>
    <button v-if="rows.length>3" type="button" @click="expanded=!expanded">{{expanded?'收起':'查看全部'}}</button>
  </section>
</template>
<style scoped>
.pickup-feed{border-radius:12px;border:1px solid var(--accent,#267c69);padding:11px 17px;background:var(--accent-soft,#e9f8f1);color:var(--text,#133c34);margin:14px 0}
.feed-title,.feed-row{display:flex;justify-content:space-between;align-items:center;gap:10px}
.feed-title strong,.pickup-feed button{color:var(--accent,#096f5d)}
.pickup-feed button{padding:5px 0;font-weight:600;font-size:13px;min-height:30px;background:transparent;border:0;cursor:pointer}
.feed-row{padding:10px 0;font-size:14px;border-top:1px solid color-mix(in srgb,currentColor 13%,transparent)}
.feed-row span{min-width:0;overflow-wrap:anywhere}
.feed-row span+span{flex:none;text-align:right;font-size:13px}
.feed-row small{display:block;margin-top:4px;font-size:12px;color:var(--text-2,#4c655f)}
</style>
