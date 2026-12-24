<script setup>
import {ref,watch,computed} from "vue";
import {readRestock} from "../services/restock.js"
import {post} from "../api.js";
import {useActiveLoad} from "../composables/useActiveLoad.js";
import {appendCart,quantity,number,loadCart,flushCart} from "../flows.js";
import {state,locate,inventory,go,changed,toast} from "../state.js";
import Refill from "../components/Refill.vue";
import {useCoverage,issueText,restockTarget} from "../components/stock.js";

const modes={pending:"待补货",covered:"已列齐",pinned:"常备料",paused:"已暂停"};
const scopes={default:"默认提醒",frequent:"常用",chips:"芯片",all:"全部分类"};
const scope=ref("default"),chipThreshold=ref(2),target=ref("");
const mode=ref("pending"),threshold=ref(10),items=ref([]),refill=ref(null);
const query=ref(""),loading=ref(false),failure=ref(""),busy=ref(false),errors=ref([]);
const regular=computed(()=>["pending","covered"].includes(mode.value));
const invalid=computed(()=>regular.value&&(!quantity(threshold.value)||!quantity(chipThreshold.value)));
const custom=computed(()=>regular.value&&(threshold.value!==10||chipThreshold.value!==2));
const filtered=computed(()=>!!query.value.trim()||regular.value&&(scope.value!=="default"||custom.value));
function resetLimits(){threshold.value=10;chipThreshold.value=2}
function resetFilters(){scope.value="default";query.value="";target.value="";resetLimits()}
watch(restockTarget,it=>{
  if(!it)return;
  restockTarget.value=null;
  if(it.profile!==state.profileVersion)return;
  resetFilters();
  mode.value=it.mode;query.value=it.name;target.value=it.lowKey;
},{immediate:true});
const shown=computed(()=>{
  const words=query.value.trim().toLowerCase().split(/\s+/);
  return items.value.map((item,index)=>({item,index})).filter(({item:it})=>{
    if(regular.value&&(mode.value==="pending")!==!!it.unlistedQty)return false;
    if(target.value)return it.lowKey===target.value;
    const text=[it.name,it.code,it.brand,it.package,...it.bins,it.sub,it.spec].join(" ").toLowerCase();
    return words.every(word=>text.includes(word));
  });
});
const ready=computed(()=>shown.value.map(r=>r.item).filter(it=>it.unlistedQty&&!it.review&&!it.paused));
const total=computed(()=>ready.value.reduce((sum,it)=>sum+it.unlistedQty,0));
const checkCount=computed(()=>shown.value.filter(({item})=>item.review&&item.unlistedQty).length);
const {results:coverage,choose:useFriend}=useCoverage(computed(()=>shown.value.flatMap(({item,index})=>
  !item.paused&&item.unlistedQty?[{index,item,qty:item.unlistedQty}]:[])));
let version;
const load=useActiveLoad([
  () => state.dataVersion, () => state.cartVersion, regular, () => mode.value==="paused",
  () => regular.value ? threshold.value : 10, () => regular.value ? chipThreshold.value : 2,
  () => regular.value ? scope.value : "default",
], async ([,,isRegular,paused,limit,chipLimit,source],_,current) => {
 failure.value="";
 if(invalid.value){loading.value=false;return}
 loading.value=true;
 try{
   const result=await readRestock({threshold:limit,chipThreshold:chipLimit,scope:source,
     pinned:+(!isRegular&&!paused),paused:+paused,detail:1});
   if(current()){items.value=result.items;errors.value=result.errors;version=result.cartVersion}
 }catch(e){if(current())failure.value=e.message;return false}
 finally{if(current())loading.value=false}
}, {delay:(values,previous)=>{
  if(previous.length && (values[4]!==previous[4] || values[5]!==previous[5])){
    loading.value=true;
    return 220;
  }
  return 0;
}});
async function buy(rows){
 if(busy.value||loading.value||failure.value||invalid.value||!rows.length)return;
 busy.value=true;
 const profile=state.profileVersion;
 try{
   if(!await loadCart()||!await flushCart()||profile!==state.profileVersion)return;
   if(version!==state.cartVersion){load();return toast("采购清单已变化，请核对更新后的数量")}
   // 已关联的原库位数量继续保留，当前来源只更新到剩余目标量。
   const caution=rows.some(it=>it.review)?"请确认仍需备货，并核对已有采购和项目缺口。本次作为独立补货加入。\n":"";
   await appendCart(rows.map(it=>({...it,qty:it.targetQty})),"补货提醒",caution);
 }finally{busy.value=false}
}
async function togglePause(it){
 if(busy.value)return;
 busy.value=true;
 try{
   await post("/api/restock",{sub:it.sub,key:it.key,paused:!it.paused});
   changed();toast(it.paused?"已恢复提醒":"已暂停此规格的提醒，可在「已暂停」恢复");
 }catch{}finally{busy.value=false}
}
</script>
<template>
<section class="restock-page">
  <div class="page-title">
    <div><h1>补货提醒</h1><p>可用量已扣项目预留，待列量再扣已关联采购。常备料优先，再按领用频次和件数排序。</p></div>
    <button v-if="mode==='covered'" class="btn" @click="go('purchase')">查看采购清单 →</button>
    <button v-else-if="mode!=='paused'" class="btn btn-blue" :disabled="busy||loading||!!failure||invalid||!ready.length" @click="buy(ready)">
      {{filtered?"加入筛选项":"批量加入采购"}}{{ready.length&&!loading&&!invalid?' · '+ready.length+' 项':''}}
    </button>
  </div>
  <div class="actions breathing">
    <div class="mode-seg">
      <button v-for="(label,key) in modes" :key="key" :class="{active:mode===key}" :aria-pressed="mode===key" @click="mode=key">{{label}}</button>
    </div>
    <input v-model="query" class="stock-filter" type="search" aria-label="筛选补货物料" placeholder="型号、编码、库位…" @input="target=''">
    <button v-if="filtered" class="link" @click="resetFilters">清除筛选</button>
  </div>
  <div v-if="regular" class="restock-tools">
    <div class="restock-scopes" role="group" aria-label="补货范围">
      <button v-for="(label,key) in scopes" :key="key" :aria-pressed="scope===key" @click="scope=key;target=''">{{label}}</button>
    </div>
    <div class="limits">
      <label>普通料下限<input class="short" aria-label="默认阈值" v-model.number="threshold" type="number" min="1" :aria-invalid="!quantity(threshold)"></label>
      <label>芯片下限<input class="short" aria-label="芯片阈值" v-model.number="chipThreshold" type="number" min="1" :aria-invalid="!quantity(chipThreshold)"></label>
    </div>
    <div class="rule-hint">
      <span v-if="scope==='default'">电子元件和所有常备料。紧固件、工具、开发板和模块可在「全部分类」查看。</span>
      <span v-else-if="scope==='frequent'">近 90 天至少领用 2 笔的电子元件。只统计本机手动和 BOM 有效出库。</span>
      <span v-else-if="scope==='chips'">包括单片机、电源管理、通信、存储、运放等芯片，常备芯片沿用自定下限。</span>
      <span v-else>含紧固件、工具、开发板和模块。非默认提醒项需单独确认。</span>
      <span v-if="custom">临时下限只影响当前列表，常备下限和首页角标保持不变。</span>
    </div>
  </div>
  <div class="notice bad" v-if="invalid" role="alert">请填写大于零的整数。
    <button v-if="!quantity(threshold)" class="link" @click="threshold=10">恢复默认 10 件</button>
    <button v-if="!quantity(chipThreshold)" class="link" @click="chipThreshold=2">恢复芯片 2 件</button>
  </div>
  <div v-else-if="failure" class="notice bad" role="alert">{{failure}} <button class="link" @click="load">重试</button></div>
  <div v-else-if="loading" class="hint" role="status">正在核对库存、预留与清单…</div>
  <template v-else-if="shown.length">
    <p class="notice" v-if="errors.length">{{errors.length}} 个项目暂时无法核对，请逐项确认补货量。<button class="link" @click="go('boms')">查看项目</button></p>
    <div class="shelf-status" role="status">
      <span>共 {{shown.length}} 项 <template v-if="ready.length"> · 可加入 <b>{{number(total)}}</b> 件</template>
        <span class="warn" v-if="checkCount"> · {{checkCount}} 项需核对，批量加入时跳过</span></span>
      <span v-if="target">已定位到此规格</span>
    </div>
    <div class="table-wrap">
      <table><thead><tr><th>型号 / 分类</th><th>品牌</th><th>封装</th><th>库位</th><th>可用 / 下限</th><th>待列采购</th><th>操作</th></tr></thead>
        <tbody><tr v-for="{item:it,index:i} in shown" :key="it.lowKey">
          <td><button v-if="it.qty" class="link strong" @click="locate(it)">{{it.name}}</button><b v-else>{{it.name}}</b>
            <small>{{it.sub}} {{it.family==="chip"?"· 芯片":""}} {{it.pinned?"· 常备":""}} {{it.code}}</small>
            <small class="compact-spec">{{[it.brand,it.package,...it.bins].filter(Boolean).join(' · ')}}</small>
            <small v-if="it.spec">{{it.spec}}</small>
            <small v-if="it.issueCount" class="issue-basis" :title="'最近领用 '+it.lastIssued">{{it.frequent?"常用 · ":""}}{{issueText(it)}}</small>
            <small v-if="it.depleted" class="warn">已领空 · 最近领用 {{it.lastIssued}}，请核对是否继续备货</small>
            <small v-else-if="it.absent">原库存行已移除</small>
            <small v-else-if="it.family==='other'&&!it.pinned&&!it.paused">未设常备 · 仅在全部分类显示</small>
            <small v-if="it.projectCount" class="warn">{{it.projectCount}} 个批次有相似缺料 <button class="link" @click="go('assistant')">核对项目</button></small>
            <small v-if="it.otherCartQty" class="warn">清单另有相似物料 {{number(it.otherCartQty)}} 件 <button class="link" @click="go('purchase')">核对采购</button></small>
            <small v-if="it.dup" class="warn">原表有重复行，请核对</small>
          </td>
          <td>{{it.brand||"—"}}</td><td>{{it.package||"—"}}</td><td>{{it.bins.join('、')||"—"}}</td>
          <td class="numeric"><b :class="{warn:it.gap&&!it.paused}">{{number(it.available)}}</b> / {{number(it.threshold)}}
            <small v-if="it.held">在库 {{number(it.qty)}} · 预留 {{number(it.held)}}</small>
          </td>
          <td class="numeric"><b :class="{good:!it.unlistedQty}">{{it.paused?"已暂停":it.unlistedQty?number(it.unlistedQty)+" 件":it.gap?"已列齐":"充足"}}</b>
            <small v-if="it.listedQty">缺 {{number(it.gap)}} · 已列 {{number(it.listedQty)}}</small>
          </td>
          <td><div class="actions">
            <button v-if="!it.paused&&it.bins.length===1" class="link" @click="refill=it">{{it.pinned?"改下限":"设常备"}}</button>
            <button v-if="!it.pinned" class="link" :disabled="busy" @click="togglePause(it)">{{it.paused?"恢复提醒":"暂停"}}</button>
            <template v-if="!it.paused&&it.unlistedQty">
              <button class="link" @click="useFriend(i,it,it.unlistedQty)">{{coverage[i]?.available?'好友可补 '+coverage[i].available:'找好友'}}</button>
              <button class="link strong" :disabled="busy" @click="buy([it])">{{it.review?'单独补货':it.listedQty?'补齐采购':'加入采购'}}</button>
            </template>
            <button v-else-if="it.listedQty" class="link" @click="go('purchase')">查看采购</button>
          </div></td>
        </tr></tbody>
      </table>
    </div>
  </template>
  <div v-else-if="filtered" class="blank panel"><b>没有符合筛选的物料</b><button class="link" @click="resetFilters">查看默认提醒</button></div>
  <div class="blank panel" v-else><b>{{({pending:"没有待补的物料",covered:"暂无已列齐的补货项",pinned:"尚未设置常备料",paused:"没有暂停的提醒"})[mode]}}</b><button class="link" @click="inventory()">打开库存 →</button></div>
  <p class="hint">同分类、同型号、品牌、封装和规格的库存合并计算。常备料按指定库位和自定下限提醒，用完仍保留。近 90 天领用至少 2 笔的电子料标为常用，领空后单独核对。</p>
  <Refill v-if="refill" :item="refill" @close="refill=null"/>
</section>
</template>
<style scoped>
.restock-tools,.limits,.limits label,.restock-scopes{display:flex;align-items:center;flex-wrap:wrap}
.restock-tools{justify-content:space-between;gap:8px 14px;padding:0 0 12px;border-bottom:var(--bd)}
.restock-scopes{gap:4px}
.restock-scopes button{min-height:32px;border:0;border-radius:7px;padding:5px 11px;color:var(--text-2);font-size:var(--fs-sm);background:none;cursor:pointer}
.restock-scopes button:hover{background:var(--surface-3);color:var(--text)}
.restock-scopes button[aria-pressed=true]{color:var(--accent);background:color-mix(in srgb,var(--accent) 12%,transparent);font-weight:600}
.limits{gap:14px}
.limits label{flex-direction:row;gap:7px;font:inherit;font-size:var(--fs-sm);color:var(--text-2);letter-spacing:0}
.limits input.short{width:76px!important;min-height:32px}
.rule-hint{flex-basis:100%;font-size:var(--fs-sm);line-height:1.6;color:var(--text-2)}
.issue-basis{color:var(--text-2);font-variant-numeric:tabular-nums}
.restock-page .stock-filter{margin-left:auto}
.restock-page .actions.breathing{margin-bottom:12px}
.restock-page td small {max-width:32ch;white-space:normal;overflow-wrap:anywhere}
.restock-page td small:not(.compact-spec){display:block}
.restock-page th:nth-child(n+5){text-align:right}
.restock-page td .actions {justify-content:flex-end;gap:12px;flex-wrap:wrap}
.restock-page td:not(.numeric){white-space:normal;overflow-wrap:anywhere}
.restock-page td button.link {white-space:normal}
.restock-page .mode-seg{max-width:100%;flex-wrap:wrap}
@container inventory (max-width:860px){
  .restock-page td .compact-spec{display:block}
  .restock-page td:is(:nth-child(2),:nth-child(3)){display:none}
  .restock-page td.numeric small{max-width:16ch}
}
@container inventory (max-width:500px){
  .restock-scopes{width:100%;justify-content:space-between}
  .restock-scopes button{padding-inline:5px}
  .limits{gap:8px;justify-content:space-between;width:100%}
  .limits input.short{width:64px!important}
  .restock-page .mode-seg{width:100%}
  .restock-page .mode-seg button{flex:1;padding-inline:3px}
}
</style>
