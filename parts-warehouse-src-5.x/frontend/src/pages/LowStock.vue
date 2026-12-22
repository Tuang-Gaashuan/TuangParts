<script setup>
import {ref,watch,computed} from "vue";
import {get} from "../api.js";
import {appendCart,quantity} from "../flows.js";
import {state,locate,go} from "../state.js";
import Refill from "../components/Refill.vue";
import {useCoverage} from "../components/stock.js";
const threshold=ref(10),items=ref([]),pinned=ref(false),refill=ref(null);
const low=computed(()=>items.value.filter(i=>i.qty<i.threshold));
const {results:coverage,choose:useFriend}=useCoverage(computed(()=>items.value.flatMap((item,index)=>
  item.qty<item.threshold?[{index,item,qty:item.threshold-item.qty}]:[])));
async function load(){
 if(!quantity(threshold.value))threshold.value=10;
 try{items.value=(await get("/api/lowstock",{threshold:threshold.value,pinned:pinned.value?1:0})).items}catch{}
}
watch(()=>[state.dataVersion,pinned.value],load,{immediate:true});
function buy(rows){appendCart(rows.map(it=>({...it,qty:Math.max(1,it.threshold-it.qty)})),"补货提醒")}
</script>
<template>
<section>
  <div class="page-title"><div><h1>补货提醒</h1><p>自动提醒按在库数计算。指定常备料后，库存归零仍会保留提醒。</p></div>
    <button class="btn btn-blue" :disabled="!low.length" @click="buy(low)">全部加入采购</button>
  </div>
  <div class="actions breathing"><div class="mode-seg"><button :class="{active:!pinned}" @click="pinned=false">待补货</button><button :class="{active:pinned}" @click="pinned=true">常备料</button></div>
    <span class="count-badge">{{items.length}} 行</span><span class="spacer"></span>
    <label v-if="!pinned" class="inline">默认阈值<input class="short" v-model.number="threshold" type="number" min="1" @change="load"></label>
  </div>
  <div v-if="items.length" class="table-wrap">
    <table><thead><tr><th>型号 / 分类</th><th>品牌</th><th>封装</th><th>库位</th><th>在库 / 阈值</th><th>需补</th><th>操作</th></tr></thead>
      <tbody><tr v-for="(it,i) in items" :key="it.sub+JSON.stringify(it.key)">
        <td><button v-if="it.qty" class="link strong" @click="locate(it)">{{it.name}}</button><b v-else>{{it.name}}</b><small>{{it.sub}} {{it.pinned?"· 常备":""}}</small></td>
        <td>{{it.brand||"—"}}</td><td>{{it.package||"—"}}</td><td>{{it.location||"—"}}</td>
        <td class="numeric"><b :class="{warn:it.qty<it.threshold}">{{it.qty}}</b> / {{it.threshold}}</td><td>{{Math.max(0,it.threshold-it.qty)}}</td>
        <td><div class="actions nowrap">
          <button class="link" @click="refill=it">{{it.pinned?"改阈值":"设常备"}}</button>
          <template v-if="it.qty<it.threshold"><button class="link" @click="useFriend(i,it,it.threshold-it.qty)">{{coverage[i]?.available?'好友可补 '+coverage[i].available:'找好友'}}</button><button class="link" @click="buy([it])">加入采购</button></template>
        </div></td>
      </tr></tbody>
    </table>
  </div>
  <div class="blank panel" v-else><b>{{pinned?"尚未设置常备料":"没有低于阈值的物料"}}</b><button class="link" @click="go('browse',{sub:'',targetKey:null})">打开库存 →</button></div>
  <p class="hint">常备阈值优先。其他库存中，单片机默认低于 2 件提醒，工具类不提醒。更改本页默认阈值仅影响本次筛选。</p>
  <Refill v-if="refill" :item="refill" @close="refill=null"/>
</section>
</template>
