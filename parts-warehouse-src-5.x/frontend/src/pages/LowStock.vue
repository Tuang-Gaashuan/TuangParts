<script setup>
import {ref,watch,computed} from "vue";
import {get} from "../api.js";
import {appendCart,quantity,number} from "../flows.js";
import {listed} from "../cartSources.js";
import {state,locate,inventory,go} from "../state.js";
import Refill from "../components/Refill.vue";
import {useCoverage} from "../components/stock.js";
const threshold=ref(10),items=ref([]),pinned=ref(false),refill=ref(null);
const query=ref(""),loading=ref(false),failure=ref(""),buying=ref(false);
const gap=it=>Math.max(0,it.threshold-it.qty);
const shown=computed(()=>{
  const words=query.value.trim().toLowerCase().split(/\s+/);
  return items.value.map((item,index)=>({item,index})).filter(({item:it})=>{
    const text=[it.name,it.code,it.brand,it.package,it.location,it.sub,it.spec].join(" ").toLowerCase();
    return words.every(word=>text.includes(word));
  });
});
const low=computed(()=>shown.value.map(r=>r.item).filter(gap));
const total=computed(()=>low.value.reduce((sum,it)=>sum+gap(it),0));
const invalid=computed(()=>!pinned.value&&!quantity(threshold.value));
const {results:coverage,choose:useFriend}=useCoverage(computed(()=>items.value.flatMap((item,index)=>
  gap(item)?[{index,item,qty:gap(item)}]:[])));
let seq=0;
async function load(){
 const id=++seq;
 failure.value="";
 if(invalid.value){loading.value=false;return}
 loading.value=true;
 try{
   const result=await get("/api/lowstock",{threshold:pinned.value?10:threshold.value,pinned:pinned.value?1:0},{quiet:true});
   if(id===seq)items.value=result.items;
 }catch(e){if(id===seq)failure.value=e.message}
 finally{if(id===seq)loading.value=false}
}
watch(()=>[state.dataVersion,pinned.value,threshold.value],load,{immediate:true});
async function buy(rows){
 if(buying.value||loading.value||failure.value||invalid.value||!rows.length)return;
 buying.value=true;
 try{await appendCart(rows.map(it=>({...it,qty:gap(it)})),"补货提醒")}
 finally{buying.value=false}
}
</script>
<template>
<section class="restock-page">
  <div class="page-title">
    <div><h1>补货提醒</h1><p>按在库数补到下限。常备料领空后仍保留提醒。</p></div>
    <button class="btn btn-blue" :disabled="buying||loading||!!failure||invalid||!low.length" @click="buy(low)">{{query.trim()?'筛选结果加入采购':'全部加入采购'}}</button>
  </div>
  <div class="actions breathing">
    <div class="mode-seg">
      <button :class="{active:!pinned}" :aria-pressed="!pinned" @click="pinned=false">待补货</button>
      <button :class="{active:pinned}" :aria-pressed="pinned" @click="pinned=true">常备料</button>
    </div>
    <input v-model="query" class="stock-filter" type="search" aria-label="筛选补货物料" placeholder="型号、分类、库位…">
    <span class="spacer"></span>
    <label v-if="!pinned" class="inline">默认阈值<input class="short" v-model.number="threshold" type="number" min="1" :aria-invalid="invalid"></label>
  </div>
  <div class="notice bad" v-if="invalid" role="alert">请填写大于零的整数。<button class="link" @click="threshold=10">恢复默认 10 件</button></div>
  <div v-else-if="failure" class="notice bad" role="alert">{{failure}} <button class="link" @click="load">重试</button></div>
  <div v-else-if="loading" class="hint" role="status">正在核对库存与下限…</div>
  <template v-else-if="shown.length">
    <div class="shelf-status" role="status">
      <span>{{shown.length}} 行 · {{low.length}} 行需补 <b>{{number(total)}}</b> 件</span>
      <button class="link" v-if="query" @click="query=''">清除筛选</button>
    </div>
    <div class="table-wrap">
      <table><thead><tr><th>型号 / 分类</th><th>品牌</th><th>封装</th><th>库位</th><th>在库 / 阈值</th><th>需补</th><th>操作</th></tr></thead>
        <tbody><tr v-for="{item:it,index:i} in shown" :key="it.lowKey+(it.dup?':'+i:'')">
          <td><button v-if="it.qty" class="link strong" @click="locate(it)">{{it.name}}</button><b v-else>{{it.name}}</b>
            <small>{{it.sub}} {{it.pinned?"· 常备":""}}</small>
            <small class="compact-spec">{{[it.brand,it.package,it.location].filter(Boolean).join(' · ')}}</small>
          </td>
          <td>{{it.brand||"—"}}</td><td>{{it.package||"—"}}</td><td>{{it.location||"—"}}</td>
          <td class="numeric"><b :class="{warn:gap(it)}">{{number(it.qty)}}</b> / {{number(it.threshold)}}</td>
          <td class="numeric"><b>{{number(gap(it))}}</b>
            <small v-if="listed(state.cart,it)">已列 {{number(listed(state.cart,it))}}</small>
          </td>
          <td><div class="actions nowrap">
            <button class="link" @click="refill=it">{{it.pinned?"改阈值":"设常备"}}</button>
            <template v-if="gap(it)">
              <button class="link" @click="useFriend(i,it,gap(it))">{{coverage[i]?.available?'好友可补 '+coverage[i].available:'找好友'}}</button>
              <button class="link" :disabled="buying" @click="buy([it])">{{listed(state.cart,it)?'更新采购':'加入采购'}}</button>
            </template>
            <button v-if="!gap(it)&&listed(state.cart,it)" class="link" @click="go('purchase')">核对采购</button>
          </div></td>
        </tr></tbody>
      </table>
    </div>
  </template>
  <div v-else-if="query.trim()" class="blank panel"><b>没有符合筛选的物料</b><button class="link" @click="query=''">清除筛选</button></div>
  <div class="blank panel" v-else><b>{{pinned?"尚未设置常备料":"没有低于阈值的物料"}}</b><button class="link" @click="inventory()">打开库存 →</button></div>
  <p class="hint">常备阈值优先。其他库存中，单片机默认低于 2 件提醒，工具类不提醒。本页默认阈值仅影响本次筛选。已列采购的数量在收货前仍计入缺口。</p>
  <Refill v-if="refill" :item="refill" @close="refill=null"/>
</section>
</template>
