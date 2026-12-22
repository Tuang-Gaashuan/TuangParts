<script setup>
import {ref,computed,onActivated,watch,nextTick} from "vue";
import {get,post,openPath,DESKTOP} from "../api.js";
import {state,go,ask,toast,changed,findFriend} from "../state.js";
import {loadCart,markCart,flushCart,newId,number,quantity,partText} from "../flows.js";
import {openMarket,native,money} from "../market.js";
import {sourceTotal,resizeSources} from "../cartSources.js";
import CategoryPicker from "../components/CategoryPicker.vue";
import StudioBatch from "../components/StudioBatch.vue";
import StudioRisk from "../components/StudioRisk.vue";
import Checkout from "../components/Checkout.vue";
import PricedBatch from "../components/PricedBatch.vue";
import PurchaseReview from "../components/PurchaseReview.vue";
import Modal from "../components/Modal.vue";
const tab=ref("cart"), status=ref(null), studio=ref(null),linkError=ref(""),busy=ref("");
const review=ref(null),match=ref(null),found=ref(null),stage=ref(null),project=ref(""),receiving=ref(null),request=ref(""),name=ref("");
const batch=ref(false),verifyCost=ref(false);
const reviewTest=computed(()=>review.value?.quote?.scenarios.find(x=>x.dropPercent===review.value.quote.dropPercent));
const reviewLines=computed(()=>review.value?.quote?.lines.map(x=>({code:x.code,qty:x.actual})));
watch(review,v=>{if(!v)verifyCost.value=false});
const unmatched=computed(()=>state.cart.filter(x=>!x.code&&x.name?.trim()&&quantity(x.qty)).length);
const cartTable=ref(null),removed=ref(null),receiptError=ref(""),cartError=ref("");
const codeOK=it=>/^C\d{3,12}$/.test(it.code||"");
const readyRow=it=>quantity(it.qty)&&codeOK(it);
const remaining=computed(()=>state.cart.filter(it=>!readyRow(it)).length);
const canStage=computed(()=>state.cart.length&&!remaining.value);
const placeholder=it=>(!it.qty||Number(it.qty)===1)&&!it.sources?.length&&
 ![it.name,it.spec,it.package,it.brand,it.code,it.confirmedModel].some(x=>x?.trim());
const total=computed(()=>state.cart.reduce((n,it)=>n+(!placeholder(it)&&quantity(it.qty)?Number(it.qty):0),0));
const openQty=computed(()=>receiving.value?.items.reduce((n,it)=>n+Math.max(0,it.actualQuantity-it.received),0)||0);
const receiptQty=computed(()=>itemsIn.value.reduce((n,it)=>n+Number(it.qty),0));
async function focusCell(index, name){
 await nextTick();
 const input=cartTable.value?.querySelectorAll("tbody tr")[index]?.querySelector('[aria-label="'+name+'"]');
 input?.focus();input?.select();
}
function nextIssue(){
 const index=state.cart.findIndex(it=>!readyRow(it));
 if(index<0)return;
 const it=state.cart[index];
 focusCell(index,!quantity(it.qty)?"采购数量":it.name||it.code?"立创编码":"采购型号")
}
function removeAt(index){
 const [item]=state.cart.splice(index,1);
 removed.value={index,item};
 markCart();
}
function restoreLine(){
 const {index,item}=removed.value;
 state.cart.splice(index,0,item);
 removed.value=null;markCart();focusCell(index,"采购型号");
}
watch(()=>state.cart,()=>{removed.value=null});
async function readCart(reload=false){
 cartError.value="";
 if(!await loadCart(reload))cartError.value="采购清单读取失败，请重试。";
}
const itemsIn=computed(()=>receiving.value?.items.filter(x=>x.qty>0)||[]);
const kw=it=>[it.name,it.package,it.spec].filter(Boolean).join(" ");
const saved=computed(()=>!state.cartReady?"加载中":state.cartConflict?"需处理冲突":state.cartBusy?"保存中":state.cartDirty?"未保存":"已保存到本机");
const net=computed(()=>studio.value?"已连接":busy.value==="status"?"连接中…":"未连接");
let requestSignature="",connectionVersion=0;
function settings(){state.settingsTab="studio";state.settingsOpen=true}
function resetStudio(){
 connectionVersion++;requestSignature="";
 receiving.value=stage.value=review.value=match.value=studio.value=null;
 project.value=request.value=receiptError.value=linkError.value="";batch.value=false;
 if(tab.value==="stage")tab.value="cart";
}
watch(()=>state.settings?.studio_dir,(v,old)=>{
 if(old===undefined||v===old)return;
 resetStudio();
 if(state.page==="purchase"&&!busy.value)connect();
});
async function connect(){
 if(busy.value)return;
 busy.value="status"; linkError.value="";
 try{
   const id=connectionVersion;
   const result=await get("/api/studio/status",null,{quiet:true});
   if(connectionVersion!==id)return;
   if(studio.value?.connection && studio.value.connection!==result.connection)resetStudio();
   studio.value=result;
 }catch(e){studio.value=null;linkError.value=e.message}
 finally{busy.value=""}
}
onActivated(async()=>{
 if(state.cartLabel){name.value=state.cartLabel;tab.value="cart";state.cartLabel=""}
 await readCart();
 if(!studio.value&&!linkError.value)connect()
 if(!status.value)try{status.value=await get("/api/taobao/status",null,{quiet:true})}catch{}
});
function add(){
 state.cart.push({name:"",brand:"",package:"",spec:"",qty:1,code:""});
 markCart();focusCell(state.cart.length-1,"采购型号");
}
function edit(it,k){
 if(["package","name","brand","spec"].includes(k)&&it.code){it.code="";it.confirmedModel=""}
 markCart();
}
async function clear(){
 if(!await ask("清空本仓库的采购清单？已提交的 PartsStudio 方案保留。",{danger:true,okText:"清空"}))return;
 state.cart=[];markCart();flushCart();
}
async function resetCart(){
 if(!state.cartDirty||await ask("丢弃本页未保存的修改，重新读取已保存清单？"))await readCart(true);
}
async function exportList(){
 if(!await flushCart())return;
 try{
   const r=await post("/api/purchase/export",{items:state.cart.filter(it=>it.name.trim()||it.code)});
   toast("已导出 "+r.count+" 项");openPath(r.path);
 }catch{}
}
async function tb(it,open=false){
 if(busy.value)return;
 busy.value="taobao";
 try{
   const res=await post(open?"/api/taobao/open":"/api/taobao/search",{keyword:kw(it)});
   if(!open)found.value={it,...res};
 }catch{}finally{busy.value=""}
}
async function lookup(it){
 if(busy.value)return;
 if(!match.value)match.value={it,q:it.code||it.name||"",rows:[],searched:false};
 const d=match.value;
 if(!d.q)return;
 busy.value="search";
 try{
   d.rows=(await post("/api/studio/match",{q:d.q,need:d.it})).parts;d.searched=true;
 }catch{}finally{busy.value=""}
}
async function choose(p){
 const it=match.value.it;
 if(p.fit?.rank===2)return;
 if(!await ask("确认用 "+p.code+" · "+p.model+" 匹配本行？\n"+[p.brand,p.package,p.name||p.category].filter(Boolean).join(" · ")+"\n"+p.fit.note+" · 起购 "+p.minBuy+" 件，按倍数预计配 "+p.fit.planned+" 件。请核对规格。",{okText:"选用此料号"}))return;
 selectPart(it,p);
 match.value=null;markCart();await flushCart();
}
function selectPart(it,p){
 it.code=p.code; it.confirmedModel=p.model;
 if(!it.name)it.name=p.model||p.code;
 if(!it.package)it.package=p.package||"";
 if(!it.brand)it.brand=p.brand||"";
}
async function openBatch(){
 if(busy.value||!unmatched.value||!await flushCart())return;
 batch.value=true;
}
async function applyBatch(rows){
 for(const {i,part} of rows)selectPart(state.cart[i],part);
 batch.value=false;
 markCart();
 if(await flushCart())toast("已填入 "+rows.length+" 行料号，请核对后再提交");
}
async function send(){
 if(!canStage.value||busy.value||!await flushCart())return;
 const order=state.cart.map(({code,qty,name,package:pkg,brand,spec})=>({code,qty,name,package:pkg,brand,spec}));
 const payload={name:name.value.trim()||"TuangParts 缺料",items:order};
 busy.value="review";
 try{
   const id=connectionVersion, snapshot=JSON.stringify(state.cart);
   const result=await post("/api/studio/review",payload);
   if(id!==connectionVersion)return;
   if(snapshot!==JSON.stringify(state.cart))return toast("核对期间清单已更改，请重新提交","error");
   review.value={...result,payload,snapshot};
 }catch{}finally{busy.value=""}
}
async function submitReview(){
 if(!review.value||review.value.blocked||busy.value)return;
 if(review.value.snapshot!==JSON.stringify(state.cart)||state.cartConflict){
   review.value=null;return toast("采购清单已变化，请重新核对。","error");
 }
 const {payload,digest,quote}=review.value, id=connectionVersion;
 const signature=JSON.stringify(payload);
 if(!request.value||requestSignature!==signature){request.value=newId();requestSignature=signature}
 busy.value="stage";
 try{
   const result=await post("/api/studio/stage",{...payload,digest,request_id:request.value});
   if(id!==connectionVersion)return toast("方案已发到切换前的工作台，请在原项目库确认");
   stage.value={...result,estimate:quote?.complete?quote:null};
   project.value=stage.value.project;tab.value="stage";request.value="";receiving.value=null;review.value=null;
   toast("方案已提交至 PartsStudio，等待你确认");
 }catch{review.value=null}finally{busy.value=""}
}
async function switchProject(e){
 const id=e.target.value;
 e.target.value=project.value;
 if(itemsIn.value.length&&!await ask("切换项目将清除这张收货单还没登记的输入。继续？"))return;
 project.value=id;receiving.value=null;receiptError.value="";
}
async function read(){
 if(!project.value||busy.value)return;
 if(itemsIn.value.length&&!await ask("重新读取会清除已填的本次实收数量和库位。继续？"))return;
 busy.value="read";receiptError.value="";
 try{
   const id=connectionVersion;
   const r=await post("/api/studio/read",{id:project.value,connection:studio.value?.connection});
   if(id!==connectionVersion)return;
   r.req=newId();
   r.items=r.items.map(x=>({...x,qty:0,location:"",sub:x.sub||"未分类"}));
   receiving.value=r;
 }catch(e){receiptError.value=e.message}finally{busy.value=""}
}
function receiveAll(){for(const x of receiving.value.items)x.qty=Math.max(0,x.actualQuantity-x.received)}
async function receive(){
 if(busy.value)return;
 if(receiving.value.items.some(x=>x.qty!==0&&(!quantity(x.qty)||x.qty>x.actualQuantity-x.received)))return toast("本次数量必须是未收货范围内的整数","error");
 const lines=itemsIn.value.map(({qty,sub,receipt,location,received})=>({qty,sub,receipt,location,received}));
 if(!lines.length||!await ask("确认已实际收到 "+lines.length+" 行，共 "+lines.reduce((s,x)=>s+Number(x.qty),0)+" 件？\n将按所填分类和库位入库。",{okText:"确认实收"}))return;
 busy.value="receive";
 try{
   await post("/api/studio/receive",{request_id:receiving.value.req,project:receiving.value.project,sheet:receiving.value.sheet,items:lines});changed();
   receiving.value=null;
   toast("已登记实收，可在账本核对");busy.value="";await read();
 }catch(e){receiptError.value=e.message}finally{busy.value=""}
}
watch(()=>state.cartLabel,v=>{if(v&&state.page==="purchase"){tab.value="cart";name.value=v;state.cartLabel=""}});
</script>
<template>
<section class="purchase-page">
  <div class="page-title">
    <div><h1>采购与收货</h1><p>{{tab==='sheets'?'按表内单价和拟购量复核，分批计券，无需连接 PartsStudio。':'从缺料到采购方案，按实际到货数量分批入库。'}}</p></div>
    <button v-if="tab!=='sheets'" class="btn" @click="settings" title="工作台连接设置" :disabled="!!busy">
      <span :class="['live-dot',{muted:!studio}]"></span>PartsStudio · {{net}}<template v-if="studio?.release?.build"> · b{{studio.release.build}}</template>
      <svg class="ic ic-sm"><use href="#i-sliders"/></svg>
    </button>
  </div>
  <div v-if="tab!=='sheets'&&linkError" class="notice">{{linkError}} <button class="link" @click="settings">设置连接</button> <button class="link" @click="connect">重试</button></div>
  <div v-else-if="tab!=='sheets'&&studio?.catalogMismatch" class="notice">当前商品库与安装包所附版本不同，请核对更新记录。 <button class="link" @click="settings">查看版本</button></div>
  <div class="tabbar" role="group" aria-label="采购视图">
    <button :class="{current:tab==='cart'}" @click="tab='cart'">采购清单 <em>{{state.cart.length}}</em></button>
    <button :class="{current:tab==='sheets'}" :aria-pressed="tab==='sheets'" @click="tab='sheets'">采购表复核</button>
    <button v-if="stage" :class="{current:tab==='stage'}" @click="tab='stage'">方案预览</button>
    <button :class="{current:tab==='receive'}" @click="tab='receive';connect()">项目收货</button>
  </div>
  <PurchaseReview v-show="tab==='sheets'"/>
  <template v-if="tab==='cart'">
    <div class="actions breathing">
      <button class="btn btn-sm" :disabled="!state.cartReady||!!busy" @click="add">＋ 添加一行</button>
      <button v-if="unmatched" class="btn btn-sm" :disabled="!studio||!!busy||state.cartConflict" @click="openBatch">批量匹配料号</button>
      <button class="btn btn-sm" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg>用券试算</button>
      <PricedBatch v-if="state.cart.length" compact :disabled="!!busy&&busy!=='status'"/>
      <button class="btn btn-sm" :disabled="!state.cart.length" @click="exportList">导出清单</button>
      <button class="btn btn-sm btn-ghost" v-if="state.cart.length" @click="clear">清空</button>
      <span class="spacer"></span>
      <small role="status" :class="{warn:state.cartConflict||cartError}">{{cartError||saved}}</small>
      <button class="link" v-if="!state.cartReady||state.cartConflict" @click="resetCart">重新读取</button>
      <button class="link" v-else-if="state.cartDirty&&!state.cartBusy" @click="flushCart">重试保存</button>
    </div>
    <div v-if="state.cartConflict" class="notice" role="alert">另一窗口已更新清单。本页修改尚未保存，请先核对，再决定是否重新读取。</div>
    <div class="cart-overview actions" v-if="state.cart.length||removed">
      <template v-if="state.cart.length">
        <span><b>{{number(total)}}</b> 件需求</span>
        <span class="small-meter" aria-hidden="true"><i :style="{width:100*(1-remaining/state.cart.length)+'%'}"></i></span>
        <span>{{state.cart.length-remaining}} / {{state.cart.length}} 行已填料号和数量</span>
        <button class="link" v-if="remaining" @click="nextIssue">定位未填项 →</button>
      </template>
      <span class="spacer"></span>
      <span v-if="removed" role="status">已移除 {{removed.item.name||removed.item.code||'空行'}} <button class="link" @click="restoreLine">撤销移除</button></span>
    </div>
    <div v-if="state.cart.length" class="table-wrap">
      <table ref="cartTable" class="item-table cart-table">
        <thead><tr><th>型号 / 名称</th><th>封装</th><th>品牌与规格</th><th>数量</th><th>立创 C 编码</th><th>操作</th></tr></thead>
        <tbody><tr v-for="(it,i) in state.cart" :key="i">
          <td data-caption="名称"><input v-model.trim="it.name" class="cell-input" @input="edit(it,'name')" placeholder="型号" aria-label="采购型号">
            <small v-if="it.confirmedModel&&it.confirmedModel!==it.name">已选 {{it.confirmedModel}}</small>
            <details v-if="it.sources?.length">
              <summary>{{it.sources.length}} 条需求来源</summary>
              <small v-for="(s,j) in it.sources" :key="j">{{s.label}} {{s.kind==='bom'?'· 批次 '+s.batchId.slice(-6)+' 第 '+(s.rootIndex+1)+' 行':''}} × {{s.qty}}</small>
              <small v-if="it.qty>sourceTotal(it)">手工数量 × {{it.qty-sourceTotal(it)}}</small>
              <small>手工减量先减手工数量，再从最后一条来源扣减。</small>
            </details></td>
          <td data-caption="封装"><input v-model.trim="it.package" class="cell-input" @input="edit(it,'package')" placeholder="封装" aria-label="采购封装"></td>
          <td data-caption="品牌与规格"><input v-model.trim="it.brand" class="cell-input" @input="edit(it,'brand')" placeholder="品牌" aria-label="采购品牌"><input v-model.trim="it.spec" class="cell-input" @input="edit(it,'spec')" placeholder="规格" aria-label="采购规格"></td>
          <td data-caption="数量"><input v-model.number="it.qty" :aria-invalid="!quantity(it.qty)" class="cell-input short" @input="markCart" @change="resizeSources(it);markCart()" type="number" min="1" aria-label="采购数量"></td>
          <td data-caption="立创 C 编码"><div class="actions"><input class="cell-input code-col" :aria-invalid="!!it.code&&!codeOK(it)" :value="it.code" @input="it.code=$event.target.value.trim().toUpperCase();it.confirmedModel='';markCart()" placeholder="C 编码" aria-label="立创编码">
          <button class="link" :disabled="!!busy||!studio" @click="lookup(it)">匹配</button></div></td>
          <td data-caption=""><div class="actions">
            <button class="link" :disabled="!it.name" @click="findFriend(it,it.qty)">找好友</button>
            <button class="link" :disabled="!!busy||!it.name" @click="tb(it)">淘宝比价</button>
            <button class="iconbtn" :aria-label="'移除 '+(it.name||it.code||'空行')" title="移除" @click="removeAt(i)">×</button>
          </div></td>
        </tr></tbody>
      </table>
    </div>
    <div v-else-if="!state.cartReady" class="panel blank" role="status">{{cartError||"正在读取采购清单…"}}</div>
    <div v-else class="panel blank"><svg class="ic"><use href="#i-cart"/></svg><b>采购清单为空</b><p>从 BOM 缺料或补货提醒加入，也可以手动填写。</p>
      <div class="actions"><button class="link" @click="go('outbound')">去核料 →</button><button class="link" @click="go('lowstock')">去补货 →</button></div>
    </div>
    <div v-if="state.cart.length" class="sheet breathing">
      <div class="actions"><input v-model="name" class="grow" maxlength="64" placeholder="新项目名称（默认 TuangParts 缺料）" aria-label="采购项目名称">
        <button class="btn btn-blue" :disabled="!!busy||!canStage||!studio||state.cartConflict" @click="send">{{busy==='review'?'核对料号…':busy==='stage'?'正在生成方案…':'提交至 PartsStudio'}}</button>
      </div>
      <p class="hint">{{canStage?"在工作台确认后再到「项目收货」读取。":"给每行填写正整数数量并选择立创 C 编码后可提交。"}} 报价与库存是历史快照，请在商城复核。</p>
    </div>
    <p class="hint"><button class="link" @click="go('intake',{intakeTab:'orders'})">导入淘宝订单 →</button>　淘宝客户端{{status?.clientRunning?"运行中":status?.path?"未运行":"未连接"}} · 仅点击比价时查询商品。导出文件保存在当前仓库的「采购清单」目录。</p>
  </template>
  <template v-else-if="tab==='stage'&&stage">
    <div class="sheet breathing">
      <div class="row-title"><h2>{{stage.name}}</h2><span class="tag amber">待工作台确认</span></div>
      <p>工作台项目金额 <b class="price">{{stage.amount==null?'待核实':money(stage.amount)}}</b><template v-if="stage.estimate&&stage.amount!=null"> · 原清单单批试算 <b>{{money(stage.estimate.payCents)}}</b></template> · 未含运费</p>
      <p v-if="stage.estimate&&stage.amount!=null" class="hint">项目按工作台阶梯价计算。单批试算按原清单的实购量和本机已领券计算，最终以商城结算为准。</p>
      <button v-if="DESKTOP&&studio?.release?.kind==='desktop'" class="btn btn-sm" @click="native('studio-window').catch(()=>{})">打开工作台确认</button>
      <p class="hint">请在 PartsStudio 打开同名项目，点击「外部 Agent 方案」复核并应用。实物到货后再登记收货。没有提交商城订单。</p><p v-if="stage.warning" class="warn">{{stage.warning}}</p>
      <StudioRisk :plan="stage" :key="stage.preview"/>
    </div>
    <div class="table-wrap"><table><thead><tr><th>料号</th><th>需求</th><th>起购 / 倍数</th><th>配单量</th><th>历史库存</th><th>小计</th></tr></thead>
      <tbody><tr v-for="it in stage.items" :key="it.itemId"><td>{{it.model}}<small>{{it.code}} · {{it.package}} · {{it.brand}}</small></td><td>{{it.requestedQuantity}}</td><td>{{it.minimumQuantity}} / {{it.quantityMultiple}}</td><td class="strong">{{it.actualQuantity}}</td><td :class="{warn:it.stock<it.actualQuantity}">{{it.stock}}</td><td>{{money(it.amountCents)}}</td></tr></tbody>
    </table></div>
  </template>
  <template v-else-if="tab==='receive'">
    <div class="sheet breathing">
      <div class="actions">
        <select :value="project" :disabled="!!busy" class="grow" aria-label="选择工作台项目" @change="switchProject"><option value="">选择已应用方案的 PartsStudio 项目</option><option v-for="p in studio?.projects||[]" :key="p.id" :value="p.id">{{p.name}} · {{p.items}} 行 · {{p.updatedAt?.slice(0,10)}} · {{p.id.slice(0,6)}}</option></select>
        <button class="btn" :disabled="!!busy" @click="connect">刷新项目</button><button class="btn btn-blue" :disabled="!project||!!busy||!studio" @click="read">{{busy==='read'?'读取中…':'读取已保存清单'}}</button>
      </div>
      <p class="hint">只登记实际到货的数量。已收数按当前仓库、项目和工作台明细记录，跨仓库或工作台删除后重建的明细请自行核对。</p>
    </div>
    <p v-if="receiptError" role="alert" class="notice bad">{{receiptError}} <button class="link" :disabled="!!busy" @click="read">重新读取</button></p>
    <template v-if="receiving">
      <p class="warn" v-if="receiving.warning">{{receiving.warning}}</p>
      <StudioRisk :plan="receiving" :key="receiving.sheet"/>
      <div class="actions breathing"><b>{{receiving.name}}</b><span role="status">{{openQty?"待收 "+number(openQty)+" 件 · 本次 "+number(receiptQty)+" 件":"已全部收货"}}</span><span class="spacer"></span><button class="btn btn-sm" :disabled="!!busy||!openQty" @click="receiveAll">填入全部未收数</button><button class="btn btn-blue btn-sm" :disabled="!!busy||!itemsIn.length" @click="receive">{{busy==="receive"?"正在入库…":"确认实收"}}</button></div>
      <div class="table-wrap">
        <table class="receipt-items"><thead><tr><th>批次 / 料号</th><th>配单量</th><th>已收</th><th>本次实收</th><th>分类</th><th>库位</th></tr></thead>
          <tbody><tr v-for="it in receiving.items" :key="it.receipt">
            <td data-caption="批次 / 料号">{{it.model}} · {{it.code}}<small>{{[it.batchName,it.package,it.brand].filter(Boolean).join(" · ")}}</small></td><td data-caption="配单量">{{it.actualQuantity}}</td><td data-caption="已收" :class="{good:it.received===it.actualQuantity,warn:it.received>it.actualQuantity}">{{it.received}}</td>
            <td data-caption="本次实收"><input type="number" class="short" v-model.number="it.qty" min="0" :max="Math.max(0,it.actualQuantity-it.received)" :disabled="!!busy||it.received>=it.actualQuantity" aria-label="本次实收"></td>
            <td class="receipt-category" data-caption="分类"><CategoryPicker v-model="it.sub" :item="it" with-uncat @update:model-value="it.manual=true"/><small>{{it.manual?"手动选择":it.categoryReason}}</small></td><td data-caption="库位"><input class="short" v-model.trim="it.location" aria-label="收货库位" placeholder="库位" :disabled="!!busy"></td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </template>
  <StudioBatch v-if="batch" @close="batch=false" @apply="applyBatch"/>
  <Modal v-if="review" wide @close="!busy&&(review=null)">
    <div class="row-title"><h3>核对采购方案</h3><span class="tag">{{review.distinct}} 种料号</span></div>
    <p v-if="review.missingCodes?.length" role="alert" class="notice">工作台仅匹配 {{review.covered}} / {{review.distinct}} 种料号，{{review.missingCodes.length}} 种待补全。请查看下方逐行原因。</p>
    <p class="hint">方案「{{review.payload.name}}」按相同编码合计配单量。请核对型号、规格和封装。</p>
    <div class="pick-list review-list">
      <div v-for="(it,i) in review.lines" :key="i" class="line">
        <div class="spacer"><b>{{it.need||it.code}} × {{it.qty}} → {{it.model}}</b>
          <small>{{[it.code,it.package,it.brand,it.name].filter(Boolean).join(" · ")}}</small>
          <small :class="it.rank===2?'bad':it.rank===1?'warn':'good'">{{it.note}}</small>
        </div>
        <div>{{it.planned==null?"无法估算":"预计配 "+it.planned+" 件"}}<small>起购 {{it.minBuy||"未知"}} · 倍数 {{it.quantityMultiple||"—"}}</small></div>
      </div>
    </div>
    <section class="review-cost" v-if="review.quote?.complete">
     <div class="actions"><b>按本机已领券估计 {{money(review.quote.payCents)}}</b><span class="spacer"></span><button class="link" @click="verifyCost=true" :disabled="!!busy">核对商城折后价</button></div>
     <p v-if="review.quote.lines.some(x=>x.bomEstimate&&!x.entered)" class="hint">BOM 折后估价按实购量计算。工作台普通项目按阶梯原价显示，金额可能不同。</p>
     <p v-if="review.quote.enteredCount" class="hint">已填 {{review.quote.enteredCount}} 行折后券前价。工作台仍按历史报价生成方案。</p>
     <p v-else-if="!review.quote.applied.length" class="hint">未计入可抵扣券。请在「立创领券」核实持券情况。</p>
     <p class="warn" v-if="reviewTest?.lost.length">未填行再降 {{reviewTest.dropPercent}}% 将失去 {{reviewTest.lost.length}} 张原券，预计要付 {{money(reviewTest.payCents)}}。点上方核价可看差额。</p>
     <p v-for="x in review.quote.lost" :key="x.key" class="warn">{{x.name}}{{x.reason}}，差 {{money(x.gapCents)}}</p>
    </section>
    <details v-if="review.quote?.issues?.length" class="hint">
      <summary>{{review.quote.issues.length}} 项报价待核</summary>
      <p v-for="(issue,i) in review.quote.issues" :key="i">{{issue.code}} · {{issue.error}}</p>
    </details>
    <p v-if="review.blocked" class="notice bad">{{review.missingCodes?.length?'存在未匹配的料号':'有明确冲突或未知起购量'}}，请返回修改料号后再提交。</p>
    <p v-else class="notice">使用历史报价。你仍需在 PartsStudio 确认方案，生成方案不会下单或增加库存。</p>
    <div class="modal-actions"><button class="btn" :disabled="!!busy" @click="review=null">返回修改</button>
      <button class="btn btn-blue" :disabled="!!busy||review.blocked" @click="submitReview">{{busy?"正在生成方案…":"生成待确认方案"}}</button></div>
  </Modal>
  <Checkout v-if="verifyCost&&review?.quote" :initial="review.quote" :batch="reviewLines" title="提交前核对" @apply="q=>review.quote=q" @close="verifyCost=false"/>
  <Modal v-if="match" wide @close="match=null">
    <div class="row-title"><h3>匹配 PartsStudio 料号</h3><button class="iconbtn" @click="match=null">×</button></div>
    <p class="hint">需求 {{match.it.name}} · {{partText(match.it)}} · {{match.it.qty}} 件。历史价格仅供参考。</p>
    <form class="actions breathing" @submit.prevent="lookup(match.it)"><input v-model.trim="match.q" required class="grow" placeholder="型号或 C 编码" aria-label="查找工作台物料"><button class="btn" :disabled="!!busy">{{busy?"查询中…":"搜索"}}</button></form>
    <div class="pick-list">
      <button v-for="p in match.rows" :key="p.code" :disabled="p.fit.rank===2||!!busy" @click="choose(p)">
        <span><b>{{p.model}} · {{p.code}}</b><small>{{[p.brand,p.package,p.name||p.category].filter(Boolean).join(' · ')}}</small>
        <small :class="p.fit.rank===0?'good':p.fit.rank===2?'bad':'warn'">{{p.fit.note}} · {{p.fit.planned==null?"无法估算":"预计配 "+p.fit.planned+" 件"}}</small></span>
        <span>起购 {{p.minBuy||"未知"}} · 倍数 {{p.quantityMultiple||"—"}}<small>库存 {{p.stock}} · ¥{{p.unit}} / 件</small></span>
      </button>
    </div>
    <p v-if="match.searched&&!match.rows.length" class="blank">未找到对应料号，请核对封装和标称值，也可直接输入 C 编码。</p>
  </Modal>
  <Modal v-if="found" wide @close="found=null">
    <div class="row-title"><h3>淘宝比价 · {{found.it.name}}</h3><button class="iconbtn" @click="found=null">×</button></div>
    <p class="hint">{{found.note}}</p><div class="line" v-for="(g,j) in found.items.slice(0,8)" :key="j"><b>¥{{g.price}}</b><span class="spacer">{{g.title}}<small>{{g.shop}} · {{g.sales}}</small></span></div>
    <p v-if="!found.items.length" class="blank">未找到商品</p>
    <div class="modal-actions"><button class="btn" @click="tb(found.it,true)">在淘宝打开</button></div>
  </Modal>
</section>
</template>
