<script setup>
import {ref,computed} from "vue"
import {get,post} from "../api.js"
import {changed,toast} from "../state.js"
import CategoryPicker from "./CategoryPicker.vue"
import Modal from "./Modal.vue"
const open=ref(false),items=ref([]),busy=ref(false),filter=ref(false)
const rows=computed(()=>items.value.filter(x=>!filter.value||!x.suggested))
const picked=computed(()=>items.value.filter(x=>!x.blocked&&x.sub&&x.sub!=="未分类"&&x.on))
const visibleCount=computed(()=>picked.value.filter(x=>!filter.value||!x.suggested).length)
async function show(){
 busy.value=true
 try{
   const d=await get("/api/categories/pending")
   items.value=d.items.map(x=>({...x,suggested:x.sub,on:!!x.sub}))
   filter.value=false;open.value=true
 }catch{}finally{busy.value=false}
}
async function apply(){
 if(!picked.value.length||busy.value)return
 busy.value=true
 try{
  const d=await post("/api/categories/apply",{items:picked.value.map(({key,qty,sub})=>({key,qty,sub}))})
  open.value=false;changed();toast("已归类 "+d.count+" 条，共 "+d.quantity+" 件，可整批撤回")
 }catch{}finally{busy.value=false}
}
</script>
<template>
 <button class="btn btn-sm" :disabled="busy" @click="show"><svg class="ic"><use href="#i-spark"/></svg>智能归类</button>
 <Modal v-if="open" wide @close="!busy&&(open=false)">
  <h3>智能归类</h3>
  <div class="actions"><span class="hint">匹配到 {{items.filter(r=>r.suggested).length}} / {{items.length}} 条 · 未选中的保留在原表</span><span class="spacer"></span><label><input type="checkbox" v-model="filter"> 只看原本未匹配</label></div>
  <p class="hint" role="status" v-if="filter&&picked.length>visibleCount">另有 {{picked.length-visibleCount}} 条已选行被筛选隐藏，确认时将一并归类。</p>
  <div v-for="(r,i) in rows" :key="JSON.stringify(r.key)+i" class="assign-row" :inert="busy">
   <input type="checkbox" v-model="r.on" :disabled="!r.sub||r.sub==='未分类'||!!r.blocked" :aria-label="'归类'+r.name">
   <div><b>{{r.name}} · {{r.qty}} 件</b><small>{{[r.code,r.brand,r.package].filter(Boolean).join(' · ')}}</small></div>
   <div><CategoryPicker v-if="!r.blocked" v-model="r.sub" :item="r" @update:modelValue="v=>r.on=!!v"/><small>{{r.sub&&r.sub!==r.suggested?"手动选择":r.reason}}</small></div>
  </div>
  <p v-if="!rows.length" class="hint">没有待处理的行。</p>
  <div class="modal-actions"><button class="btn" :disabled="busy" @click="open=false">取消</button><button class="btn btn-blue" @click="apply" :disabled="!picked.length||busy">确认归类 {{picked.length}} 条</button></div>
 </Modal>
</template>
