<script setup>
import {computed,ref,onMounted,onBeforeUnmount,onDeactivated} from "vue";
import {state,toast} from "../state.js";
import {partText,quantity,clone} from "../flows.js";
import {post} from "../api.js";
import Modal from "./Modal.vue";
const emit=defineEmits(["close","apply"]);
const initial=JSON.stringify(state.cart);
const candidates=state.cart.map((it,i)=>({it:clone(it),i})).filter(x=>!x.it.code&&x.it.name?.trim()&&quantity(x.it.qty));
const rows=ref(candidates.slice(0,100).map(x=>({...x,parts:[],selected:-1,tick:false,phase:"wait",error:""})));
const tab=ref("all"),query=ref(""),working=ref(false);
const part=r=>r.parts[r.selected];
const chosen=computed(()=>rows.value.filter(r=>r.tick&&part(r)&&part(r).fit.rank!==2));
const done=computed(()=>rows.value.filter(r=>r.phase==="done").length);
const unresolved=computed(()=>rows.value.filter(r=>r.phase==="done"&&!r.tick).length);
const visible=computed(()=>rows.value.filter(r=>(tab.value==="all"||!r.tick)&&[r.it.name,r.it.brand,r.it.package,r.it.spec].join(" ").toLowerCase().includes(query.value.toLowerCase().trim())));
let aborted=false;
function close(){aborted=true;emit("close")}
async function run(){
 if(working.value||aborted)return;
 const queue=rows.value.filter(r=>r.phase==="wait"||r.error);
 working.value=true;
 async function scan(){
  while(queue.length&&!aborted){
   const r=queue.shift();
   r.phase="search";r.error="";
   try{
    const reply=await post("/api/studio/match",{q:r.it.name,need:r.it},{quiet:true});
    if(aborted)return;
    r.parts=reply.parts;
    r.selected=r.parts.findIndex(p=>p.fit.rank!==2);
    // 仅唯一、主要参数完全相符的候选预勾选。多个同值候选由用户决定。
    r.tick=r.parts.filter(p=>p.fit.rank===0).length===1;
   }catch(e){r.error=e.message}
   finally{r.phase="done"}
  }
 }
 try{await Promise.all([scan(),scan()])}finally{working.value=false}
}
function apply(){
 if(JSON.stringify(state.cart)!==initial||state.cartConflict)return toast("采购清单已变化，请关闭后重新匹配","error");
 if(!chosen.value.length||working.value)return;
 emit("apply",chosen.value.map(r=>({i:r.i,part:part(r)})));
}
onMounted(run);
onBeforeUnmount(()=>aborted=true);
onDeactivated(close);
</script>
<template>
 <Modal wide @close="close">
  <div class="row-title">
    <h3>批量匹配料号</h3>
    <button class="iconbtn" aria-label="关闭" @click="close">×</button>
  </div>
  <p class="hint">仅检查未填编码的需求。唯一相符的候选会预先勾选，多个或参数待核对的候选请手动选择。历史价格及库存仅供参考。</p>
  <p class="notice" v-if="candidates.length>100">本次查询前 100 行，保存已选料号后可继续匹配。</p>
  <div class="actions batch-tools">
   <div class="mode-seg"><button :class="{active:tab==='all'}" @click="tab='all'">全部 {{rows.length}}</button><button :class="{active:tab==='review'}" @click="tab='review'">未选 {{unresolved}}</button></div>
   <input class="grow" type="search" v-model="query" placeholder="筛选采购需求">
   <small>{{working?'查询中':'已查完'}} {{done}} / {{rows.length}}</small>
   <button v-if="!working&&rows.some(r=>r.error)" class="link" @click="run">重试失败项</button>
  </div>
  <div class="pick-list batch-parts">
   <div class="batch-line" v-for="r in visible" :key="r.i">
    <label class="batch-title"><input type="checkbox" :aria-label="'选用 '+r.it.name" v-model="r.tick" :disabled="!part(r)">
     <span><b>{{r.it.name}} × {{r.it.qty}}</b><small>{{partText(r.it)||'未注明规格'}}</small></span>
    </label>
    <div v-if="r.phase!=='done'"><small>{{r.phase==='search'?'正在查 PartsStudio…':'等待查询'}}</small></div>
    <div v-else-if="r.error" class="bad">{{r.error}}</div>
    <div v-else-if="!r.parts.length"><b>未找到候选</b><small>可在采购清单中换用型号或立创编码。</small></div>
    <div v-else>
     <select v-model="r.selected" :aria-label="'候选料号 '+r.it.name" @change="r.tick=r.selected>=0">
      <option :value="-1">暂不选用</option>
      <option v-for="(p,j) in r.parts" :key="p.code" :value="j" :disabled="p.fit.rank===2">{{p.fit.rank===2?'禁用':p.fit.rank?'待核对':'相符'}} · {{p.code}} · {{p.model}} · {{p.brand}} · {{p.package}} · {{p.fit.note}}</option>
     </select>
     <template v-if="part(r)">
       <small>{{part(r).name||part(r).category}}</small>
       <small :class="part(r).fit.rank?'warn':'good'">{{part(r).fit.note}} · {{r.parts.length}} 个候选</small>
     </template>
     <small v-else class="warn">{{r.parts.every(p=>p.fit.rank===2)?'均不可选 · '+r.parts[0].fit.note:'已跳过此行'}}</small>
    </div>
    <div v-if="part(r)" class="batch-quantity">
      <b>{{part(r).fit.planned==null?"无法估算":"预计配 "+part(r).fit.planned+" 件"}}</b>
      <small>起购 {{part(r).minBuy||"未知"}} · 倍数 {{part(r).quantityMultiple||"—"}}</small>
      <small>库存 {{part(r).stock??'未知'}} · {{part(r).unit==null?'单价未知':'¥'+part(r).unit+'/件'}}</small>
    </div>
   </div>
   <div v-if="!visible.length" class="blank">{{working?'正在查询…':'没有符合筛选条件的需求'}}</div>
  </div>
  <div class="modal-actions"><small class="spacer">仅填入本机清单，未新建项目或下单。</small><button class="btn" @click="close">取消</button>
   <button class="btn btn-blue" :disabled="working||!chosen.length" @click="apply">填入已选 {{chosen.length}} 行</button>
  </div>
 </Modal>
</template>
<style scoped>
.batch-tools{margin:16px 0}.batch-tools input{width:160px;min-width:120px}
.batch-line{display:grid;grid-template-columns:minmax(160px,1fr) minmax(220px,2fr) minmax(130px,auto);align-items:center;gap:18px;padding:16px 6px;border-top:var(--separator);overflow-wrap:anywhere}
.batch-line>*{min-width:0}.batch-line small{display:block;margin-top:4px}
.batch-line select{width:100%;max-width:100%;text-overflow:ellipsis}
.batch-title{display:flex;align-items:flex-start;gap:10px;cursor:pointer}
.batch-title input{flex:none;width:16px;height:16px;margin-top:2px;accent-color:var(--accent)}
.batch-quantity{text-align:right}
@media(max-width:740px){.batch-line{grid-template-columns:1fr;gap:10px}.batch-quantity{text-align:left}.batch-quantity small{display:inline-block;margin-left:10px}}
</style>
