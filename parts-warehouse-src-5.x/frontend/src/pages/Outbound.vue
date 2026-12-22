<script setup>
import {computed,ref,watch,onActivated,nextTick} from "vue";
import {post} from "../api.js";
import {state,toast,changed,go,ask,findFriend} from "../state.js";
import {appendCart,newId,openBom,clone,quantity,partText,localTime,loadSocial,number} from "../flows.js";
import ParseInput from "../components/ParseInput.vue";
import Modal from "../components/Modal.vue";
import SubstituteReview from "../components/SubstituteReview.vue";
import {useCoverage} from "../components/stock.js";
import "../styles/project-polish.css";
const borrowReport=ref(null),revision=ref("");
watch(()=>JSON.stringify([state.inbox?.sharedVersion,state.inbox?.offline,state.inbox?.expires,state.inbox?.friends?.map(f=>[f.id,f.received])]),()=>borrowReport.value=null);
watch(borrowReport,(info,_,cleanup)=>{
 if(!info?.expires)return;
 const t=setTimeout(()=>borrowReport.value=null,Math.max(0,info.expires*1000-Date.now()));
 cleanup(()=>clearTimeout(t));
});
const rows=ref([]),pid=ref(""),name=ref(""),source=ref(""),copies=ref(1),held=ref(false),remaining=ref("");
const plan=ref(null), busy=ref(false), editing=ref(null), onlyMissing=ref(false), showInput=ref(true), note=ref(""), dirty=ref(false);
const draftId=ref(newId()),conflicts=ref([]);
const calculating=ref(false), planError=ref(""), saveError=ref(""), sheet=ref(), projectName=ref(), editForm=ref();
const friendCount=computed(()=>plan.value?.results.reduce((n,r)=>n+r.friendQty,0)||0);
const localCount=computed(()=>plan.value?.lines.reduce((n,r)=>n+r.qty,0)||0);
const total=computed(()=>plan.value?.results.reduce((n,r)=>n+r.need,0)||0);
const share=n=>total.value?100*n/total.value+"%":"0%";
const invalidIndex=computed(()=>rows.value.findIndex(r=>!quantity(r.item.qty)||!String(r.item.name||"").trim()));
const valid=computed(()=>!conflicts.value.length&&rows.value.length&&quantity(copies.value)&&rows.value.every(r=>quantity(r.item.qty)&&String(r.item.name||"").trim()));
const shortage=computed(()=>plan.value?.results.filter(r=>r.missing)||[]);
const substitute=ref(null), onlyCandidates=ref(false);
const canCompare=(r,i)=>r?.selected?.supplements?.length||(!r?.selected?.none&&!r?.selected?.approved&&
  !result(i)?.review&&result(i)?.alternatives?.length);
const substituteRows=computed(()=>(plan.value?.results||[]).flatMap((r,i)=>r.alternatives.length&&canCompare(rows.value[i],i)?[i]:[]));
const reviewable=computed(()=>(plan.value?.results||[]).filter((r,i)=>canCompare(rows.value[i],i)).length);
watch(plan,()=>{if(substitute.value){substitute.value=null;toast("核料结果已更新，请重新核对替代料")}});
const {results:coverage,choose:useFriend}=useCoverage(computed(()=>
  (plan.value?.results||[]).flatMap((r,index)=>r.missing?[{index,item:r.item,qty:r.missing}]:[])));
const locked=computed(()=>held.value||!!remaining.value||!!conflicts.value.length);
const issueReason=computed(()=>{
 if(!valid.value)return "请先修正标记的需求";
 if(!plan.value||calculating.value)return "请先完成核料";
 if(pid.value&&dirty.value)return "请先更新项目，再预留或出库";
 if(!localCount.value&&!friendCount.value)return substituteRows.value.length?"确认可用的替代料后再领用，未确认的数量仍计入缺口":"暂无可领物料，可更换库位、找好友或加入采购";
 return "";
});
const reserveReason=computed(()=>!pid.value?"保存项目后可预留库存":dirty.value?"请先更新项目":
 !localCount.value?"预留需要可分配的本机库存":"");
function focusInvalid(){
 if(!quantity(copies.value))return sheet.value?.querySelector('[aria-label="计划套数"]')?.focus();
 const i=invalidIndex.value;
 if(i<0)return;
 if(!String(rows.value[i].item.name||"").trim())edit(i);
 else sheet.value?.querySelectorAll('.bom-table input')[i]?.focus();
}
watch(editing,async current=>{
 if(!current)return;
 await nextTick();
 editForm.value?.querySelector("input")?.select();
});
function payload(){return {id:pid.value,draftId:draftId.value,revision:revision.value,name:name.value.trim(),source:source.value,copies:copies.value,items:rows.value,remaining:remaining.value}}
let seq=0;
async function calculate(){
  const n=++seq;
  planError.value="";
  if(!valid.value){plan.value=null;calculating.value=false;onlyMissing.value=false;return}
  calculating.value=true;
  try{
    const res=await post("/api/boms/plan",payload(),{quiet:true});
    if(n!==seq)return;
    plan.value=res;
    if(!res.shortage)onlyMissing.value=false;
    if(!reviewable.value)onlyCandidates.value=false;
  }catch(e){
    if(n===seq){plan.value=null;onlyMissing.value=false;planError.value=e.message}
  }finally{if(n===seq)calculating.value=false}
}
function invalidate(mark=true){
 borrowReport.value=null;seq++;plan.value=null;calculating.value=false;
 planError.value="";saveError.value="";
 if(mark)dirty.value=true;
 onlyMissing.value=false;onlyCandidates.value=false;
}
function reviewRow(i){
 const trigger=sheet.value?.querySelector('[data-row="'+i+'"] .sub-trigger');
 trigger?.scrollIntoView({block:"nearest"});
 trigger?.focus({preventScroll:true});
 substitute.value={i};
}
function reset(b={}){
 substitute.value=null;
 draftId.value=newId();conflicts.value=b.excelConflicts||[];
 invalidate();rows.value=clone(b.items||[]);pid.value=b.id||"";revision.value=b.revision||"";name.value=b.name||"";source.value=b.source||"手工录入";
 held.value=!!b.held;copies.value=b.copies||1;remaining.value=b.remaining||"";showInput.value=!rows.value.length;
 note.value="";dirty.value=false;editing.value=null;
 if(rows.value.length)calculate().then(async()=>{
   const inspect=b.inspect;
   if(!inspect||!plan.value)return;
   const i=plan.value.rootIndices.indexOf(inspect.index);
   const row=result(i);
   if(plan.value.batchId!==inspect.batchId||row?.item.name!==inspect.name||row?.supplierCode!==inspect.code||
     !substituteRows.value.includes(i))return toast("批次或候选库存已变化，请查看最新的核料结果");
   await nextTick();
   reviewRow(i);
 });
 else nextTick(()=>projectName.value?.focus());
}
async function fresh(){
 if(!dirty.value||await ask("清空当前未保存的编辑，新建一份需求？"))reset();
}
watch(()=>state.bom,async b=>{
 if(!b)return;
 state.bom=null;
 if(dirty.value&&!await ask("打开其他项目会放弃未保存的需求编辑。继续？"))return;
 reset(b);
},{immediate:true});
watch(()=>state.dataVersion,()=>{if(state.page==="outbound"&&valid.value&&!busy.value)calculate()});
onActivated(()=>{if(valid.value&&!calculating.value&&!busy.value&&!state.bom)calculate()});
async function parsed(res,kind){
 if(locked.value)return;
 const add=(res.items||[]).map(item=>({item:{...item,qty:item.inferred_qty?"":item.qty},selected:{}}));
 if(rows.value.length){
   const refs=rows=>rows.flatMap(r=>String(r.item.refs||"").toUpperCase().split(/[,，、;；\s]+/).filter(Boolean));
   const existing=new Set(refs(rows.value));
   const overlap=refs(add).filter(pos=>existing.has(pos));
   const warning=overlap.length?"\n有 "+overlap.length+" 个位号已存在（"+overlap.slice(0,4).join("、")+" 等），追加后将重复计量。增加板数可改「计划套数」。":"";
   if(!await ask("把解析出的 "+add.length+" 行追加到当前项目？"+warning))return;
 }
 invalidate();rows.value.push(...add);showInput.value=false;
 source.value=kind==="excel"?"表格 / 文件":"文本";
 note.value=[res.bomSheet&&"工作表「"+res.bomSheet+"」","已加入 "+add.length+" 行",
   res.fromQuote&&"已采用原板型号和位号，未带入采购替代件和凑单量",
   res.mergedBoardRows&&"已合并 "+res.mergedBoardRows+" 行跨板采购，同一位号只计一次",
   res.countedRefs&&"按位号计入 "+res.countedRefs+" 件",
   res.dropped_nc&&"已略过 "+res.dropped_nc+" 行不装配项"].filter(Boolean).join(" · ");
 await calculate();
}
function edit(i=-1){
 editing.value={i,item:i>=0?clone(rows.value[i].item):{name:"",qty:"1",package:"",brand:"",code:"",refs:"",spec:""}};
}
function saveEdit(){
 const {i,item}=editing.value;
 if(!quantity(item.qty)||!item.name.trim())return toast("请填写型号与正整数用量","error");
 if(item.code&&!/^C\d{3,12}$/i.test(item.code))return toast("请检查立创 C 编码","error");
 item.code=item.code?.toUpperCase()||"";
 if(i>=0){
   const original=rows.value[i].item;
   if(item.package!==original.package||item.name!==original.name)delete item.packageInferred;
   if(item.name!==original.name){delete item.sub;delete item.subcat;delete item.cat_key;delete item.suggestions}
   if(original.code&&original.code!==item.code)item.spec=String(item.spec||"").replace(original.code,"").trim();
   rows.value[i]={item,selected:{}};
 }else rows.value.push({item,selected:{}});
 invalidate();editing.value=null;showInput.value=false;calculate();
}
function remove(i){invalidate();rows.value.splice(i,1);if(!rows.value.length)showInput.value=true;calculate()}
const result=i=>plan.value?.results[i];
const choice=i=>{
 const s=rows.value[i].selected;
 if(s?.none)return "none";
 if(s?.supplements?.length)return "supplements";
 if(!s?.subcat)return "auto";
 const idx=result(i)?.candidates.findIndex(c=>c.subcat===s.subcat&&(s.key?JSON.stringify(c.key)===JSON.stringify(s.key):["name","brand","package","spec"].every(k=>c[k]===(s.snapshot?.[k]||""))));
 return idx>=0&&!result(i)?.review?String(idx):"review";
};
function confirmSubstitutes(candidates){
 const {i}=substitute.value;
 substitute.value=null;
 const selected={...rows.value[i].selected};
 if(candidates.length)selected.supplements=candidates.map(c=>({subcat:c.subcat,key:c.key,approved:true}));
 else delete selected.supplements;
 updateChoice(i,selected);
}
async function choose(i,e){
 const next=e.target.value;e.target.value=choice(i);
 let sel={};
 if(next==="none")sel={none:true};
 else if(next!=="auto"){
   const c=result(i).candidates[Number(next)];
   if(c.match_type==="blocked")return;
   if(c.basis&&canCompare(rows.value[i],i)&&[...result(i).alternatives,...result(i).confirmed].some(x=>
     x.subcat===c.subcat&&JSON.stringify(x.key)===JSON.stringify(c.key))){
     substitute.value={i,initial:c};return;
   }
   if(c.match_type==="similar"&&!await ask("请核对这项库存，确认后本行仅从此库位分配。\n"+c.name+" · "+partText(c)+"\n"+c.pkg_note+"\n确认允许本行使用这项替代料？",{okText:"确认替代"}))return;
   sel={subcat:c.subcat,key:c.key,approved:c.match_type==="similar",snapshot:{name:c.name,brand:c.brand,package:c.package,spec:c.spec,location:c.location,qty:c.qty}};
 }
 await updateChoice(i,sel);
}
async function updateChoice(i,sel){
 const filtered=onlyMissing.value,reviewing=onlyCandidates.value;
 rows.value[i].selected=sel;invalidate();await calculate();
 if(filtered&&plan.value?.shortage)onlyMissing.value=true;
 if(reviewing&&reviewable.value)onlyCandidates.value=true;
 await nextTick();
 const selected=sheet.value?.querySelector('[data-row="'+i+'"] select');
 (selected||sheet.value?.querySelector(".bom-table select")||sheet.value?.querySelector(".project-actions button"))?.focus({preventScroll:true});
}
async function reconcile(mode){
 const message=mode==="sheet"?"按 Excel 可见列更新项目，变更物料或匹配快照的行需重选库存。":"用保存记录恢复项目表，放弃表格中的这些改动。";
 if(!await ask(message,{okText:"确认并保存"}))return;
 busy.value=true;
 try{
   await post("/api/boms/save",{id:pid.value,revision:revision.value,resolveExcel:mode});
   changed();dirty.value=false;await openBom({id:pid.value});toast("已核对项目表");
 }catch{}finally{busy.value=false}
}
async function save(){
 if(locked.value||busy.value||!valid.value)return;
 if(!name.value.trim()){projectName.value?.focus();return toast("请输入项目名称","error")}
 busy.value=true;saveError.value="";
 try{
   const r=await post("/api/boms/save",payload());
   pid.value=r.id;revision.value=r.revision;dirty.value=false;changed();await calculate();toast("已按单板用量保存项目 · "+copies.value+" 套");
 }catch(e){saveError.value=e.message}finally{busy.value=false}
}
async function apply(action){
 if(busy.value||action!=="release"&&issueReason.value)return;
 const labels={reserve:"预留可用库存",release:"释放预留",issue:"整单出库",partial:"部分出库"};
 const qty=localCount.value;
 const desc={release:"其他项目将可以使用这些库存。",reserve:"预留 "+qty+" 件，库存总量不变。",issue:"将扣减 "+qty+" 件库存。",partial:"先扣减 "+qty+" 件，剩余 "+plan.value?.shortage+" 件保存在「BOM 项目 → 待补领」。"};
 const p={...clone(payload()),digest:plan.value?.digest,action};
 if(!await ask((name.value||"临时需求")+" · "+labels[action]+"\n"+desc[action]+(friendCount.value&&["issue","partial"].includes(action)?"\n好友已实领 "+friendCount.value+" 件，不重复扣本机库存。":""),{okText:labels[action]}))return;
 busy.value=true;
 try{
   const r=await post("/api/boms/action",p);changed();toast(r.message);
   if(action==="reserve"||action==="release"){held.value=action==="reserve";await calculate()}
   else{reset();go("boms")}
 }catch{await calculate()}finally{busy.value=false}
}
async function checkFriends(){
 if(busy.value||!state.user||!shortage.value.length)return;
 const needs=shortage.value.map(({item,missing})=>({name:item.name,code:item.code||"",package:item.package||"",spec:item.spec||"",brand:item.brand||"",qty:missing}));
 const signature=plan.value.digest;
 busy.value=true;
 try{
   // 手动核对时先刷新授权和共享箱，自动补料建议始终直接查本机。
   if(!state.user.offline)await loadSocial();
   const info=await post("/api/social/match_local",{needs});
   if(plan.value?.digest===signature)borrowReport.value={...info,needs,signature};
 }catch{}finally{busy.value=false}
}
function openOffer(i){
 const x=borrowReport.value;
 borrowReport.value=null;
 if(x.signature!==plan.value?.digest)return toast("需求已变更，请重新核料","error");
 const row=plan.value.results.indexOf(shortage.value[i]);
 findFriend(x.needs[i],x.results[i].available||x.needs[i].qty,binding(row));
}
function binding(i){
 if(!plan.value||i<0||pid.value&&dirty.value)return null;
 return {...clone(payload()),digest:plan.value.digest,rowIndex:i};
}
function toCart(){
 const p=plan.value;
 if(!p||busy.value||calculating.value)return;
 appendCart(p.results.flatMap((r,i)=>r.missing?[{...r.item,code:r.supplierCode,qty:r.missing,
   batchId:p.batchId,rootIndex:p.rootIndices[i]}]:[]),name.value);
}
const fields=[["name","型号 / 数值"],["brand","品牌"],["package","封装"],["qty","单板用量"],["spec","规格参数"],["code","立创 C 编码"],["refs","位号"]];
</script>
<template>
<section ref="sheet" class="project-sheet">
  <div class="page-title"><div><h1>核料出库</h1>
    <p v-if="remaining">按上次未领的总量补领。数量已锁定，可更换库位或确认替代料。</p>
    <p v-else-if="held">本批已预留库存，释放后可修改需求与套数。</p>
    <p v-else>每行填单板用量，按计划套数合计。相近物料需先确认替代。</p></div>
    <div class="actions"><button class="btn" :disabled="busy" @click="go('boms')">打开项目</button><button class="btn" :disabled="busy" @click="fresh">新建需求</button></div>
  </div>
  <div class="sheet">
    <div class="actions project-fields">
      <template v-if="locked"><strong class="grow">{{name}}</strong>
        <span v-if="remaining" class="tag amber">待补领</span><span v-else-if="held" class="tag green">已预留 · {{copies}} 套</span>
      </template>
      <template v-else>
        <input v-model="name" ref="projectName" class="grow" placeholder="项目名称" aria-label="项目名称" :disabled="busy" @input="dirty=true;saveError=''" @keydown.enter.prevent="save">
        <label class="inline">计划套数 <input v-model.number="copies" class="short" type="number" min="1" aria-label="计划套数" :disabled="busy" :aria-invalid="!quantity(copies)" @input="invalidate(false)" @change="calculate" @keydown.enter.prevent="$event.target.blur()"></label>
      </template>
      <button v-if="!locked" class="btn" :disabled="busy" @click="edit()">＋ 手动添加</button>
      <button v-if="rows.length&&!locked" class="btn" :disabled="busy" :aria-expanded="showInput" @click="showInput=!showInput">{{showInput?"收起导入":"追加导入"}}</button>
      <button v-if="!locked" class="btn btn-blue" :disabled="busy||!valid" @click="save">{{pid?"更新项目":"保存项目"}}</button>
    </div>
    <p v-if="saveError" class="warn" role="alert">{{saveError}} <button class="link" @click="go('boms')">核对已保存项目</button></p>
    <ParseInput v-if="showInput&&!locked" bom placeholder="例如 10k 0603 2个。导入 BOM 时，可按单板用量或位号计数，自动跳过不装配项。" @parsed="parsed"/>
    <p v-if="note" class="hint">{{note}}</p>
    <div v-if="plan" class="plan-progress" role="status">
      <div class="plan-totals">
        <b>{{remaining?"待补领":'需求'}} {{number(total)}} 件</b>
        <span class="plan-local">本机可配 {{number(localCount)}} 件</span>
        <span v-if="friendCount" class="plan-friend">好友实领 {{number(friendCount)}} 件</span>
        <span :class="plan.shortage?'warn':'good'">{{plan.shortage?'缺 '+plan.missing_rows+' 行 · '+plan.shortage+' 件':'全部齐料'}}</span>
        <button v-if="substituteRows.length" class="link" :disabled="busy||calculating" @click="reviewRow(substituteRows[0])">{{substituteRows.length}} 行可核对替代料 →</button>
        <small v-if="pid&&!held&&plan.savedCopies!==plan.copies">按 {{plan.copies}} 套试算，项目保存值为 {{plan.savedCopies}} 套</small>
        <span class="spacer"></span>
        <small v-if="plan.batchId" class="batch-ref" :title="plan.batchId">批次 {{plan.batchId.slice(-6)}}</small>
      </div>
      <div class="plan-track" aria-hidden="true"><span :style="{width:share(localCount)}"></span><span :style="{width:share(friendCount)}"></span></div>
    </div>
  </div>
  <div v-if="conflicts.length" class="sheet breathing">
    <h2>Excel 与项目记录有 {{conflicts.length}} 处差异</h2>
    <p>请先核对整张表再核料。B 至 G 列用于编辑需求，H 至 N 列是库存快照。变更物料或快照后需重选库存。</p>
    <div class="table-wrap"><table><thead><tr><th>Excel 行</th><th>字段</th><th>保存记录</th><th>表格可见值</th></tr></thead>
      <tbody><tr v-for="(c,i) in conflicts" :key="i"><td>{{c.row}}</td><td>{{c.label}}</td><td>{{c.saved||'空'}}</td><td>{{c.visible||'空'}}</td></tr></tbody>
    </table></div>
    <div class="actions">
      <button v-if="held" class="btn" :disabled="busy" @click="apply('release')">释放预留</button>
      <template v-else>
        <button class="btn btn-blue" :disabled="busy" @click="reconcile('sheet')">采用表格内容</button>
        <button class="btn" :disabled="busy" @click="reconcile('saved')">恢复保存记录</button>
      </template>
    </div>
  </div>
  <template v-else-if="rows.length">
    <div class="actions project-actions" :aria-busy="calculating||busy">
      <template v-if="plan"><b>{{remaining?'本批 '+rows.length+' 行':'可做 '+plan.kits+' / '+plan.copies+' 套'}}</b>
        <label v-if="plan.shortage" class="inline"><input type="checkbox" v-model="onlyMissing" @change="onlyCandidates=false">只看缺料</label>
        <label v-if="reviewable" class="inline"><input type="checkbox" v-model="onlyCandidates" @change="onlyMissing=false">只看替代料</label>
      </template>
      <span v-else-if="!valid" class="warn">请核对{{!quantity(copies)?"计划套数":"第 "+(invalidIndex+1)+" 行的型号和用量"}} <button class="link" @click="focusInvalid">定位</button></span>
      <span v-if="calculating" role="status" class="hint">核料中…</span>
      <span class="spacer"></span>
      <button class="btn btn-sm" :disabled="!valid||busy||calculating" @click="calculate">重新核料</button>
      <button v-if="plan?.shortage&&state.user" class="btn btn-sm" :disabled="busy||calculating" @click="checkFriends">整单找好友</button>
      <button v-if="plan?.shortage" class="btn btn-sm" :disabled="busy||calculating" @click="toCart">缺料加入采购</button>
      <button v-if="held" class="btn btn-sm" :disabled="busy" @click="apply('release')">释放预留</button>
      <button v-else-if="!remaining" class="btn btn-sm" :title="reserveReason" :disabled="busy||calculating||!!reserveReason" @click="apply('reserve')">预留库存</button>
      <button class="btn btn-sm btn-blue" :title="issueReason" :disabled="busy||!!issueReason" @click="apply(plan?.shortage?'partial':'issue')">{{plan?.shortage?"部分出库":"整单出库"}}</button>
    </div>
    <div v-if="planError" role="alert" class="notice">{{planError}} <button class="link" @click="calculate">重试</button></div>
    <p v-else-if="plan&&!calculating&&(issueReason||!remaining&&!held&&reserveReason)" class="plan-reason">{{issueReason||reserveReason}}</p>
    <div class="table-wrap">
      <table class="bom-table"><thead><tr><th>需求 / 型号</th><th>封装</th><th>{{remaining?"未领":"单板"}}</th><th>合计</th><th>分配方式与库位</th><th>本机已配</th><th>缺口</th><th>操作</th></tr></thead>
      <tbody><template v-for="(r,i) in rows" :key="i">
        <tr v-if="onlyCandidates?canCompare(r,i):!onlyMissing||result(i)?.missing" :data-row="i" :class="{'row-dup':!quantity(r.item.qty)||!r.item.name,'project-short':result(i)?.missing}">
          <td data-caption="需求" class="wrap"><b>{{r.item.name||"缺型号"}}</b><small>{{[r.item.brand,r.item.code&&!r.item.spec?.includes(r.item.code)?r.item.code:"",r.item.spec,r.item.refs].filter(Boolean).join(" · ")}}</small></td>
          <td data-caption="封装" :title="r.item.note||undefined">{{r.item.package||"—"}}<small v-if="r.item.packageInferred">由型号推断</small></td>
          <td :data-caption="remaining?'未领':'单板'"><input v-model="r.item.qty" aria-label="单板用量" class="short" type="number" min="1" :disabled="locked||busy" :aria-invalid="!quantity(r.item.qty)" @input="invalidate()" @change="calculate" @keydown.enter.prevent="$event.target.blur()"></td>
          <td data-caption="合计" class="numeric">{{result(i)?.need??"—"}}</td>
          <td data-caption="分配">
            <template v-if="result(i)">
              <select :value="choice(i)" aria-label="选择库存" :disabled="held||busy||calculating" @change="choose(i,$event)">
                <option value="auto">自动分配 · 同规格跨库位</option><option value="none">此行暂不领用</option>
                <option v-if="choice(i)==='supplements'" value="supplements" disabled>原料优先 · 已确认替代</option>
                <option v-if="choice(i)==='review'" value="review" disabled>原绑定已变化，请重新选择</option>
                <option v-for="(c,j) in result(i).candidates" :key="j" :value="String(j)" :disabled="c.match_type==='blocked'">{{c.match_type==='blocked'?'禁用':c.match_type==='similar'?'待核对':'匹配'}} · {{c.location||c.subcat}} · {{c.name}} {{partText(c)}} · 可用 {{c.qty}} {{c.pkg_note}}</option>
              </select>
              <small v-if="result(i).picks.length" class="good">{{result(i).picks.map(p=>(p.location||p.sub)+' × '+p.qty).join('，')}}</small>
              <small v-if="result(i).review" class="warn">{{result(i).reviewReason||"原绑定需复核"}}</small>
              <template v-else-if="!result(i).picks.length">
                <small v-if="!result(i).missing&&result(i).friendQty" class="good">好友实领已满足本行</small>
                <small v-else-if="r.selected?.none">已跳过本机分配</small>
                <small v-else-if="!canCompare(r,i)">{{result(i).candidates[0]?.pkg_note||"暂无可分配库存"}}</small>
              </template>
              <button v-if="canCompare(r,i)" class="link sub-trigger" :disabled="busy||calculating" @click="substitute={i}">
                <template v-if="r.selected?.supplements?.length">替代已配 {{number(result(i).substituted)}} 件 · 核对</template>
                <template v-else>核对替代料 · {{result(i).alternatives.length}} 项</template>
              </button>
            </template>
            <span v-else>等待核料</span>
          </td>
          <td data-caption="本机已配" class="numeric">{{result(i)?.allocated??"—"}}
            <small v-if="result(i)?.friendQty" class="good">好友 {{result(i).friendQty}}</small>
            <small class="warn" v-if="result(i)?.creditWarning">{{result(i).creditWarning}}</small></td>
          <td data-caption="缺口" :class="{warn:result(i)?.missing}" class="numeric">{{result(i)?.missing??"—"}}</td>
          <td data-caption=""><div class="actions">
            <button v-if="result(i)?.missing" class="link" :disabled="busy||calculating" @click="useFriend(i,r.item,result(i).missing,binding(i))">{{coverage[i]?.available?'好友可补 '+coverage[i].available:'找好友'}}</button>
            <button v-if="!locked" class="link" :disabled="busy" @click="edit(i)">编辑</button>
            <button v-if="!locked" class="iconbtn" :disabled="busy" :aria-label="'移除第 '+(i+1)+' 行'" title="移除行" @click="remove(i)">×</button>
          </div></td>
        </tr>
      </template></tbody></table>
    </div>
  </template>
  <SubstituteReview v-if="substitute&&result(substitute.i)" :index="substitute.i" :row="result(substitute.i)"
    :initial="substitute.initial" :held="held" :stale="result(substitute.i).review"
    @close="substitute=null" @confirm="confirmSubstitutes"/>
  <Modal v-if="editing" @close="editing=null">
    <h3>{{editing.i<0?"添加需求":"编辑需求"}}</h3>
    <form ref="editForm" class="stack bom-entry" @submit.prevent="saveEdit">
      <div class="bom-fields">
        <label v-for="[k,l] in fields" :key="k">
          <span>{{l}}<span v-if="k==='name'||k==='qty'" aria-hidden="true" class="required-mark"> *</span></span>
          <input v-model.trim="editing.item[k]" :required="k==='name'||k==='qty'" :type="k==='qty'?'number':'text'" min="1">
        </label>
      </div>
      <div class="modal-actions"><button type="button" class="btn" @click="editing=null">取消</button><button class="btn btn-blue">确定</button></div>
    </form>
  </Modal>
  <Modal v-if="borrowReport" wide @close="borrowReport=null">
    <div class="row-title"><h3>整单找好友</h3><button class="iconbtn" aria-label="关闭" @click="borrowReport=null">×</button></div>
    <p>共缺 {{borrowReport.needs.length}} 行，{{borrowReport.matched}} 行有匹配，{{borrowReport.covered}} 行数量够用。</p>
    <p class="notice" v-if="borrowReport.offline">{{borrowReport.expires?'正在查阅 '+localTime(borrowReport.saved)+' 的离线副本，联网后才能申请。':'好友服务离线，暂时没有可查的授权副本。'}}</p>
    <p class="hint">同一批物料只分配一次。普通库存为参考数量，仅显示有货的物料不计入件数。BOM 留在本机，未提交共享申请。</p>
    <div class="pick-list review-list">
      <div v-for="(r,i) in borrowReport.results" :key="i" class="line">
        <div class="spacer"><b>{{borrowReport.needs[i].name}} × {{borrowReport.needs[i].qty}}</b>
         <small>{{partText(borrowReport.needs[i])}}</small>
         <small v-if="r.available" class="good">{{r.offers.map(o=>o.owner+' @'+o.handle+' × '+o.qty+(o.stock?'（库存参考）':'')).join('，')}}</small>
         <small v-if="r.ask.length" class="good">{{r.ask.map(o=>o.owner+' @'+o.handle).join('、')}} 有货，数量需询问</small>
         <small v-if="r.review" class="warn">{{r.review}} 项参数需要核对，未计入可申请数量</small>
        </div>
        <span class="tag" :class="r.missing?'amber':'green'">{{r.offers.some(o=>o.stock)?'参考':'可申请'}} {{r.available}} · 仍缺 {{r.missing}}</span>
        <button class="btn btn-sm" @click="openOffer(i)">{{borrowReport.offline?"查阅副本":r.available||r.review||r.ask.length?"查看并申请":"查找"}}</button>
      </div>
    </div>
    <div class="modal-actions"><button class="btn" @click="borrowReport=null">返回核料</button></div>
  </Modal>
</section>
</template>
