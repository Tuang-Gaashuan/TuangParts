<script setup>
import {computed,ref,watch,onActivated} from "vue";
import {post} from "../api.js";
import {state,toast,changed,go,ask,findFriend} from "../state.js";
import {appendCart,clone,quantity,partText,localTime,loadSocial} from "../flows.js";
import ParseInput from "../components/ParseInput.vue";
import Modal from "../components/Modal.vue";
import {useCoverage} from "../components/stock.js";
const borrowReport=ref(null),revision=ref("");
watch(()=>JSON.stringify([state.inbox?.sharedVersion,state.inbox?.offline,state.inbox?.expires,state.inbox?.friends?.map(f=>[f.id,f.received])]),()=>borrowReport.value=null);
watch(borrowReport,(info,_,cleanup)=>{
 if(!info?.expires)return;
 const t=setTimeout(()=>borrowReport.value=null,Math.max(0,info.expires*1000-Date.now()));
 cleanup(()=>clearTimeout(t));
});
const rows=ref([]),pid=ref(""),name=ref(""),source=ref(""),copies=ref(1),held=ref(false),remaining=ref("");
const plan=ref(null), busy=ref(false), editing=ref(null), onlyMissing=ref(false), showInput=ref(true), note=ref(""), dirty=ref(false);
const valid=computed(()=>rows.value.length&&quantity(copies.value)&&rows.value.every(r=>quantity(r.item.qty)&&String(r.item.name||"").trim()));
const shortage=computed(()=>plan.value?.results.filter(r=>r.missing)||[]);
const {results:coverage,choose:useFriend}=useCoverage(computed(()=>
  (plan.value?.results||[]).flatMap((r,index)=>r.missing?[{index,item:r.item,qty:r.missing}]:[])));
const locked=computed(()=>held.value||!!remaining.value);
function payload(){return {id:pid.value,revision:revision.value,name:name.value.trim(),source:source.value,copies:copies.value,items:rows.value,remaining:remaining.value}}
let seq=0;
async function calculate(){
  if(!valid.value){plan.value=null;return}
  const n=++seq;
  try{
    const res=await post("/api/boms/plan",payload());
    if(n===seq)plan.value=res;
  }catch{if(n===seq)plan.value=null}
}
function invalidate(){borrowReport.value=null;seq++;plan.value=null;dirty.value=true;onlyMissing.value=false}
function reset(b={}){
 invalidate();rows.value=clone(b.items||[]);pid.value=b.id||"";revision.value=b.revision||"";name.value=b.name||"";source.value=b.source||"手工录入";
 held.value=!!b.held;copies.value=b.copies||1;remaining.value=b.remaining||"";showInput.value=!rows.value.length;
 note.value="";dirty.value=false;editing.value=null;
 if(rows.value.length)calculate();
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
onActivated(()=>{if(valid.value&&!busy.value&&!state.bom)calculate()});
async function parsed(res,kind){
 if(locked.value)return;
 const add=(res.items||[]).map(item=>({item:{...item,qty:item.inferred_qty?"":item.qty},selected:{}}));
 if(rows.value.length&&!await ask("把解析出的 "+add.length+" 行追加到当前项目？"))return;
 invalidate();rows.value.push(...add);showInput.value=false;
 source.value=kind==="excel"?"表格 / 文件":"文本";
 note.value="已加入 "+add.length+" 行"+(res.dropped_nc?"，已略过 "+res.dropped_nc+" 行不贴件":"");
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
   if(item.name!==original.name){delete item.sub;delete item.cat_key}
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
 if(!s?.subcat)return "auto";
 const idx=result(i)?.candidates.findIndex(c=>c.subcat===s.subcat&&(s.key?JSON.stringify(c.key)===JSON.stringify(s.key):["name","brand","package","spec"].every(k=>c[k]===(s.snapshot?.[k]||""))));
 return idx>=0&&!result(i)?.review?String(idx):"review";
};
async function choose(i,e){
 const next=e.target.value;e.target.value=choice(i);
 let sel={};
 if(next==="none")sel={none:true};
 else if(next!=="auto"){
   const c=result(i).candidates[Number(next)];
   if(c.match_type==="blocked")return;
   if(c.match_type==="similar"&&!await ask("此候选需要人工核对。\n"+c.name+" · "+partText(c)+"\n"+c.pkg_note+"\n确认允许本行使用这项替代料？",{okText:"确认替代"}))return;
   sel={subcat:c.subcat,key:c.key,approved:c.match_type==="similar",snapshot:{name:c.name,brand:c.brand,package:c.package,spec:c.spec,location:c.location,qty:c.qty}};
 }
 rows.value[i].selected=sel;invalidate();calculate();
}
async function save(){
 if(!name.value.trim())return toast("请输入项目名称","error");
 busy.value=true;
 try{
   const r=await post("/api/boms/save",payload());
   pid.value=r.id;revision.value=r.revision;dirty.value=false;changed();await calculate();toast("已按单板用量保存项目 · "+copies.value+" 套");
 }catch{}finally{busy.value=false}
}
async function apply(action){
 const labels={reserve:"预留可用库存",release:"释放预留",issue:"整单出库",partial:"部分出库"};
 const qty=plan.value?.lines.reduce((s,l)=>s+l.qty,0)||0;
 const desc={release:"其他项目将可以使用这些库存。",reserve:"预留 "+qty+" 件，库存总量不变。",issue:"将扣减 "+qty+" 件库存。",partial:"先扣减 "+qty+" 件，剩余 "+plan.value?.shortage+" 件保存在「BOM 项目 → 待补领」。"};
 const p={...clone(payload()),digest:plan.value?.digest,action};
 if(!await ask((name.value||"临时需求")+" · "+labels[action]+"\n"+desc[action],{okText:labels[action]}))return;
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
   if(plan.value?.digest===signature)borrowReport.value={...info,needs};
 }catch{}finally{busy.value=false}
}
function openOffer(i){
 const x=borrowReport.value;
 borrowReport.value=null;
 findFriend(x.needs[i],x.results[i].available||x.needs[i].qty);
}
function toCart(){appendCart(shortage.value.map(r=>({...r.item,code:r.supplierCode,qty:r.missing})),name.value)}
const fields=[["name","型号 / 数值"],["brand","品牌"],["package","封装"],["qty","单板用量"],["spec","规格参数"],["code","立创 C 编码"],["refs","位号"]];
</script>
<template>
<section>
  <div class="page-title"><div><h1>核料出库</h1><p>每行填单板用量。系统按套数合计，优先分配完全匹配的库存。</p></div>
    <div class="actions"><button class="btn" @click="go('boms')">打开项目</button><button class="btn" @click="fresh">新建需求</button></div>
  </div>
  <div class="sheet">
    <div class="actions">
      <input v-model="name" class="grow" placeholder="项目名称" aria-label="项目名称" :disabled="locked" @input="dirty=true">
      <label class="inline">{{remaining?"待补领":"计划套数"}} <input v-model.number="copies" class="short" type="number" min="1" aria-label="计划套数" :disabled="locked" @input="plan=null;seq++;onlyMissing=false" @change="calculate"></label>
      <button v-if="!locked" class="btn" @click="edit()">＋ 手动添加</button>
      <button v-if="rows.length&&!locked" class="btn" @click="showInput=!showInput">{{showInput?"收起导入":"追加导入"}}</button>
      <button v-if="!locked" class="btn btn-blue" :disabled="busy||!valid" @click="save">{{pid?"更新项目":"保存项目"}}</button>
    </div>
    <ParseInput v-if="showInput&&!locked" placeholder="每行一种物料，例如 10k 0603 2个。也可以导入含型号和数量列的 BOM 表格。" @parsed="parsed"/>
    <p v-if="note" class="hint">{{note}}</p>
    <p v-if="held" class="notice">本项目已预留库存，修改项目前请先释放预留。</p>
    <p v-if="remaining" class="notice">正在处理上次未领的数量。这里已经是总缺口，直接按 1 份领用。</p>
  </div>
  <template v-if="rows.length">
    <div class="actions breathing">
      <template v-if="plan"><b>可做 {{plan.kits}} / {{plan.copies}} 套</b>
        <span :class="['tag',plan.shortage?'amber':'green']">{{plan.shortage?'缺 '+plan.missing_rows+' 行 · '+plan.shortage+' 件':'全部齐料'}}</span>
        <label v-if="plan.shortage" class="inline"><input type="checkbox" v-model="onlyMissing">只看缺料</label>
      </template>
      <span v-else-if="!valid" class="warn">有缺失或无效的型号、用量或套数，请先修正标记行。</span>
      <span class="spacer"></span>
      <button class="btn btn-sm" :disabled="!valid||busy" @click="calculate">重新核料</button>
      <button v-if="plan?.shortage&&state.user" class="btn btn-sm" :disabled="busy" @click="checkFriends">整单找好友</button>
      <button v-if="plan?.shortage" class="btn btn-sm" @click="toCart">缺料加入采购</button>
      <button v-if="held" class="btn btn-sm" :disabled="busy" @click="apply('release')">释放预留</button>
      <button v-else-if="!remaining" class="btn btn-sm" :title="!pid||dirty?'请先保存项目':''" :disabled="busy||!pid||dirty||!plan?.lines.length" @click="apply('reserve')">预留库存</button>
      <span v-if="pid&&dirty" class="warn">请先更新项目</span>
      <button class="btn btn-sm btn-blue" :disabled="busy||!!pid&&dirty||!plan?.lines.length" @click="apply(plan?.shortage?'partial':'issue')">{{plan?.shortage?"部分出库":"整单出库"}}</button>
    </div>
    <div class="table-wrap">
      <table class="bom-table"><thead><tr><th>需求 / 型号</th><th>封装</th><th>{{remaining?"未领":"单板"}}</th><th>合计</th><th>分配方式与库位</th><th>已配</th><th>缺口</th><th>操作</th></tr></thead>
      <tbody><template v-for="(r,i) in rows" :key="i">
        <tr v-if="!onlyMissing||result(i)?.missing" :class="{'row-dup':!quantity(r.item.qty)||!r.item.name}">
          <td data-caption="需求" class="wrap"><b>{{r.item.name||"缺型号"}}</b><small>{{[r.item.brand,r.item.spec,r.item.refs].filter(Boolean).join(" · ")}}</small></td>
          <td data-caption="封装">{{r.item.package||"—"}}</td>
          <td :data-caption="remaining?'未领':'单板'"><input v-model="r.item.qty" aria-label="单板用量" class="short" type="number" min="1" :disabled="locked" @input="invalidate" @change="calculate"></td>
          <td data-caption="合计" class="numeric">{{result(i)?.need??"—"}}</td>
          <td data-caption="分配">
            <template v-if="result(i)">
              <select :value="choice(i)" aria-label="选择库存" :disabled="locked" @change="choose(i,$event)">
                <option value="auto">自动分配 · 同规格跨库位</option><option value="none">此行暂不领用</option>
                <option v-if="choice(i)==='review'" value="review" disabled>原绑定已变化，请重新选择</option>
                <option v-for="(c,j) in result(i).candidates" :key="j" :value="String(j)" :disabled="c.match_type==='blocked'">{{c.match_type==='blocked'?'禁用':c.match_type==='similar'?'待核对':'匹配'}} · {{c.location||c.subcat}} · {{c.name}} {{partText(c)}} · 可用 {{c.qty}} {{c.pkg_note}}</option>
              </select>
              <small v-if="result(i).picks.length" class="good">{{result(i).picks.map(p=>(p.location||p.sub)+' × '+p.qty).join('，')}}</small>
              <small v-else-if="result(i).review" class="warn">原绑定需复核</small>
              <small v-else>{{result(i).candidates[0]?.pkg_note||"暂无可分配库存"}}</small>
            </template>
            <span v-else>等待核料</span>
          </td>
          <td data-caption="已配" class="numeric">{{result(i)?.allocated??"—"}}</td>
          <td data-caption="缺口" :class="{warn:result(i)?.missing}" class="numeric">{{result(i)?.missing??"—"}}</td>
          <td data-caption=""><div class="actions">
            <button v-if="result(i)?.missing" class="link" @click="useFriend(i,r.item,result(i).missing)">{{coverage[i]?.available?'好友可补 '+coverage[i].available:'找好友'}}</button>
            <button v-if="!locked" class="link" @click="edit(i)">编辑</button>
            <button v-if="!locked" class="iconbtn" title="移除行" @click="remove(i)">×</button>
          </div></td>
        </tr>
      </template></tbody></table>
    </div>
    <p v-if="!pid||dirty" class="hint">{{remaining?"":"保存项目后可预留库存。"}} 相近型号和未知参数需要人工核对，耐压等参数冲突的候选无法选择。</p>
  </template>
  <Modal v-if="editing" @close="editing=null">
    <h3>{{editing.i<0?"添加需求":"编辑需求"}}</h3>
    <form class="stack" @submit.prevent="saveEdit">
      <label v-for="[k,l] in fields" :key="k">{{l}}<input v-model.trim="editing.item[k]" :required="k==='name'||k==='qty'" :type="k==='qty'?'number':'text'" min="1"></label>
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
