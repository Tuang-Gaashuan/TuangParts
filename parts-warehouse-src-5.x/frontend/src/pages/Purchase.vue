<script setup>
import {ref,computed,onActivated,watch} from "vue";
import {get,post,openPath,DESKTOP} from "../api.js";
import {state,go,ask,toast,changed,findFriend} from "../state.js";
import {loadCart,markCart,flushCart,newId,number,quantity,partText} from "../flows.js";
import {openMarket,startStudio} from "../market.js";
import CategoryPicker from "../components/CategoryPicker.vue";
import StudioBatch from "../components/StudioBatch.vue";
import StudioRisk from "../components/StudioRisk.vue";
import Checkout from "../components/Checkout.vue";
import Modal from "../components/Modal.vue";
const tab=ref("cart"), status=ref(null), studio=ref(null),path=ref(""),config=ref(false),linkError=ref(""),busy=ref("");
const review=ref(null),match=ref(null),found=ref(null),stage=ref(null),project=ref(""),receiving=ref(null),request=ref(""),name=ref("");
const money=cents=>"¥"+(Number(cents||0)/100).toFixed(2);
const batch=ref(false),verifyCost=ref(false);
const reviewTest=computed(()=>review.value?.quote?.scenarios.find(x=>x.dropPercent===review.value.quote.dropPercent));
const reviewLines=computed(()=>review.value?.quote?.lines.map(x=>({code:x.code,qty:x.actual})));
watch(review,v=>{if(!v)verifyCost.value=false});
const unmatched=computed(()=>state.cart.filter(x=>!x.code&&x.name?.trim()&&quantity(x.qty)).length);
const canStage=computed(()=>state.cart.length&&state.cart.every(x=>quantity(x.qty)&&/^C\d{3,12}$/.test(x.code||"")));
const itemsIn=computed(()=>receiving.value?.items.filter(x=>x.qty>0)||[]);
const kw=it=>[it.name,it.package,it.spec].filter(Boolean).join(" ");
const saved=computed(()=>!state.cartReady?"加载中":state.cartConflict?"需处理冲突":state.cartBusy?"保存中":state.cartDirty?"未保存":"已保存到本机");
const net=computed(()=>studio.value?"已连接":busy.value==="status"?"连接中…":"未连接");
let requestSignature="";
async function connect(){
 if(busy.value)return;
 busy.value="status"; linkError.value="";
 try{
   studio.value=await get("/api/studio/status",null,{quiet:true});
   path.value=studio.value.home;config.value=false;
 }catch(e){studio.value=null;linkError.value=e.message}
 finally{busy.value=""}
}
onActivated(async()=>{
 if(state.cartLabel){name.value=state.cartLabel;tab.value="cart";state.cartLabel=""}
 await loadCart();
 if(!studio.value&&!linkError.value){path.value=state.settings?.studio_dir||"";connect()}
 if(!status.value)try{status.value=await get("/api/taobao/status",null,{quiet:true})}catch{}
});
async function chooseDir(){const v=await window.pywebview.api.choose_dir();if(v)path.value=v}
async function configure(){
 if(!await ask("确认使用此电脑上你信任的 PartsStudio 安装目录？\n"+(path.value||"使用随包配置或环境变量")+"\n连接时会运行该目录随附的工作台接口。"))return;
 try{
   state.settings=(await post("/api/settings",{studio_dir:path.value.trim()})).settings;
   receiving.value=null;project.value="";stage.value=null;request.value="";
   await connect();
 }catch{}
}
function add(){
 state.cart.push({name:"",brand:"",package:"",spec:"",qty:1,code:""});
 markCart();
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
 if(await ask("丢弃本页未保存的修改，重新读取已保存清单？"))await loadCart(true);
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
   review.value={...await post("/api/studio/review",payload),payload};
 }catch{}finally{busy.value=""}
}
async function submitReview(){
 if(!review.value||review.value.blocked||busy.value)return;
 const {payload,digest}=review.value;
 const signature=JSON.stringify(payload);
 if(!request.value||requestSignature!==signature){request.value=newId();requestSignature=signature}
 busy.value="stage";
 try{
   stage.value=await post("/api/studio/stage",{...payload,digest,request_id:request.value});
   project.value=stage.value.project;tab.value="stage";request.value="";receiving.value=null;review.value=null;
   toast("方案已提交至 PartsStudio，等待你确认");
 }catch{review.value=null}finally{busy.value=""}
}
async function read(){
 if(!project.value||busy.value)return;
 busy.value="read";receiving.value=null;
 try{
   const r=await post("/api/studio/read",{id:project.value});
   r.req=newId();
   r.items=r.items.map(x=>({...x,qty:0,location:"",sub:x.sub||"未分类"}));
   receiving.value=r;
 }catch{}finally{busy.value=""}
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
   toast("已登记实收，可在账本核对");busy.value="";await read();
 }catch{}finally{busy.value=""}
}
watch(()=>state.cartLabel,v=>{if(v&&state.page==="purchase"){tab.value="cart";name.value=v;state.cartLabel=""}});
</script>
<template>
<section>
  <div class="page-title">
    <div><h1>采购与收货</h1><p>从缺料到采购方案，按实际到货数量分批入库。</p></div>
    <button class="btn" @click="config=!config"><span :class="['live-dot',{muted:!studio}]"></span>PartsStudio · {{net}}<svg class="ic ic-sm"><use href="#i-chevron-down"/></svg></button>
  </div>
  <div v-if="linkError&&!config" class="notice">{{linkError}} <button class="link" @click="config=true">设置连接</button> <button class="link" @click="connect">重试</button> <button class="link" v-if="DESKTOP" @click="async()=>{if(await startStudio())connect()}">启动工作台</button></div>
  <div v-if="config" class="sheet breathing">
    <h3>本机 PartsStudio</h3><p class="hint">先启动工作台并启用外部 Agent 接入，再选择含 launcher.mjs 的安装目录。此设置适用于本机全部仓库。</p>
    <div class="actions"><input class="grow" v-model="path" placeholder="PartsStudio 安装目录" aria-label="PartsStudio 安装目录"><button v-if="DESKTOP" class="btn" @click="chooseDir">浏览</button><button class="btn btn-blue" :disabled="!!busy" @click="configure">保存并连接</button></div>
    <p v-if="linkError" class="bad">{{linkError}}</p>
    <p v-if="studio" class="hint">本地目录 {{number(studio.catalog.parts)}} 款 · {{studio.catalog.brands}} 个品牌 · 数据构建于 {{studio.catalog.builtAt?.slice(0,10)}}</p>
  </div>
  <div class="tabbar">
    <button :class="{current:tab==='cart'}" @click="tab='cart'">采购清单 <em>{{state.cart.length}}</em></button>
    <button v-if="stage" :class="{current:tab==='stage'}" @click="tab='stage'">方案预览</button>
    <button :class="{current:tab==='receive'}" @click="tab='receive';connect()">项目收货</button>
  </div>
  <template v-if="tab==='cart'">
    <div class="actions breathing">
      <button class="btn btn-sm" :disabled="!state.cartReady||!!busy" @click="add">＋ 添加一行</button>
      <button v-if="unmatched" class="btn btn-sm" :disabled="!studio||!!busy||state.cartConflict" @click="openBatch">批量匹配料号</button>
      <button class="btn btn-sm" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg>用券试算</button>
      <button class="btn btn-sm" :disabled="!state.cart.length" @click="exportList">导出清单</button>
      <button class="btn btn-sm btn-ghost" v-if="state.cart.length" @click="clear">清空</button>
      <span class="spacer"></span>
      <small>{{saved}}</small>
      <button class="link" v-if="!state.cartReady||state.cartConflict" @click="resetCart">重新读取</button>
      <button class="link" v-else-if="state.cartDirty&&!state.cartBusy" @click="flushCart">重试保存</button>
    </div>
    <div v-if="state.cart.length" class="table-wrap">
      <table class="item-table cart-table">
        <thead><tr><th>型号 / 名称</th><th>封装</th><th>品牌与规格</th><th>数量</th><th>立创 C 编码</th><th>操作</th></tr></thead>
        <tbody><tr v-for="(it,i) in state.cart" :key="i">
          <td data-caption="名称"><input v-model.trim="it.name" class="cell-input" @input="edit(it,'name')" placeholder="型号" aria-label="采购型号">
            <small v-if="it.confirmedModel&&it.confirmedModel!==it.name">已选 {{it.confirmedModel}}</small></td>
          <td data-caption="封装"><input v-model.trim="it.package" class="cell-input" @input="edit(it,'package')" placeholder="封装" aria-label="采购封装"></td>
          <td data-caption="品牌与规格"><input v-model.trim="it.brand" class="cell-input" @input="edit(it,'brand')" placeholder="品牌" aria-label="采购品牌"><input v-model.trim="it.spec" class="cell-input" @input="edit(it,'spec')" placeholder="规格" aria-label="采购规格"></td>
          <td data-caption="数量"><input v-model.number="it.qty" class="cell-input short" @input="markCart" type="number" min="1" aria-label="采购数量"></td>
          <td data-caption="立创 C 编码"><div class="actions"><input class="cell-input code-col" :value="it.code" @input="it.code=$event.target.value.trim().toUpperCase();it.confirmedModel='';markCart()" placeholder="C 编码" aria-label="立创编码">
          <button class="link" :disabled="!!busy||!studio" @click="lookup(it)">匹配</button></div></td>
          <td data-caption=""><div class="actions">
            <button class="link" :disabled="!it.name" @click="findFriend(it,it.qty)">找好友</button>
            <button class="link" :disabled="!!busy||!it.name" @click="tb(it)">淘宝比价</button>
            <button class="iconbtn" title="移除" @click="state.cart.splice(i,1);markCart()">×</button>
          </div></td>
        </tr></tbody>
      </table>
    </div>
    <div v-else class="panel blank"><svg class="ic"><use href="#i-cart"/></svg><b>采购清单为空</b><p>从 BOM 缺料或补货提醒加入，也可以手动填写。</p>
      <div class="actions"><button class="link" @click="go('outbound')">去核料 →</button><button class="link" @click="go('lowstock')">去补货 →</button></div>
    </div>
    <div v-if="state.cart.length" class="sheet breathing">
      <div class="actions"><input v-model="name" class="grow" maxlength="64" placeholder="新项目名称（默认 TuangParts 缺料）" aria-label="采购项目名称">
        <button class="btn btn-blue" :disabled="!!busy||!canStage||!studio||state.cartConflict" @click="send">{{busy==='review'?'核对料号…':busy==='stage'?'正在生成方案…':'提交至 PartsStudio'}}</button>
      </div>
      <p class="hint">{{canStage?"在工作台确认后再到「项目收货」读取。":"给每行填写正整数数量并选择立创 C 编码后可提交。"}} 报价与库存是历史快照，请在商城复核。</p>
    </div>
    <p class="hint">淘宝客户端{{status?.clientRunning?"运行中":status?.path?"未运行":"未连接"}} · 仅点击比价时查询商品。导出文件保存在当前仓库的「采购清单」目录。</p>
  </template>
  <template v-else-if="tab==='stage'&&stage">
    <div class="sheet breathing">
      <div class="row-title"><h2>{{stage.name}}</h2><span class="tag amber">待工作台确认</span></div>
      <p>历史报价合计 <b class="price">{{money(stage.amount)}}</b> · 未含运费</p>
      <p class="hint">请在 PartsStudio 打开同名项目，点击「外部 Agent 方案」复核并应用。实物到货后再登记收货。没有提交商城订单。</p><p v-if="stage.warning" class="warn">{{stage.warning}}</p>
      <StudioRisk :plan="stage" :key="stage.preview"/>
    </div>
    <div class="table-wrap"><table><thead><tr><th>料号</th><th>需求</th><th>起购 / 倍数</th><th>配单量</th><th>历史库存</th><th>小计</th></tr></thead>
      <tbody><tr v-for="it in stage.items" :key="it.itemId"><td>{{it.model}}<small>{{it.code}} · {{it.package}} · {{it.brand}}</small></td><td>{{it.requestedQuantity}}</td><td>{{it.minimumQuantity}} / {{it.quantityMultiple}}</td><td class="strong">{{it.actualQuantity}}</td><td :class="{warn:it.stock<it.actualQuantity}">{{it.stock}}</td><td>{{money(it.amountCents)}}</td></tr></tbody>
    </table></div>
  </template>
  <template v-else>
    <div class="sheet breathing">
      <div class="actions">
        <select v-model="project" :disabled="!!busy" class="grow" aria-label="选择工作台项目" @change="receiving=null"><option value="">选择已应用方案的 PartsStudio 项目</option><option v-for="p in studio?.projects||[]" :key="p.id" :value="p.id">{{p.name}} · {{p.items}} 行 · {{p.updatedAt?.slice(0,10)}} · {{p.id.slice(0,6)}}</option></select>
        <button class="btn" :disabled="!!busy" @click="connect">刷新项目</button><button class="btn btn-blue" :disabled="!project||!!busy||!studio" @click="read">{{busy==='read'?'读取中…':'读取已保存清单'}}</button>
      </div>
      <p class="hint">只登记实际到货的数量。已收数按当前仓库、项目和工作台明细记录，跨仓库或工作台删除后重建的明细请自行核对。</p>
    </div>
    <template v-if="receiving">
      <p class="warn" v-if="receiving.warning">{{receiving.warning}}</p>
      <StudioRisk :plan="receiving" :key="receiving.sheet"/>
      <div class="actions breathing"><b>{{receiving.name}}</b><span class="spacer"></span><button class="btn btn-sm" @click="receiveAll">填入全部未收数</button><button class="btn btn-blue btn-sm" :disabled="!!busy||!itemsIn.length" @click="receive">确认实收</button></div>
      <div class="table-wrap">
        <table><thead><tr><th>批次 / 料号</th><th>配单量</th><th>已收</th><th>本次实收</th><th>分类</th><th>库位</th></tr></thead>
          <tbody><tr v-for="it in receiving.items" :key="it.receipt">
            <td>{{it.model}} · {{it.code}}<small>{{it.batchName}} · {{it.package}} · {{it.brand}}</small></td><td>{{it.actualQuantity}}</td><td :class="{good:it.received===it.actualQuantity,warn:it.received>it.actualQuantity}">{{it.received}}</td>
            <td><input type="number" class="short" v-model.number="it.qty" min="0" :max="Math.max(0,it.actualQuantity-it.received)" :disabled="it.received>=it.actualQuantity" aria-label="本次实收"></td>
            <td class="receipt-category"><CategoryPicker v-model="it.sub" :item="it" with-uncat @update:model-value="it.manual=true"/><small>{{it.manual?"手动选择":it.categoryReason}}</small></td><td><input class="short" v-model.trim="it.location" placeholder="库位"></td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </template>
  <StudioBatch v-if="batch" @close="batch=false" @apply="applyBatch"/>
  <Modal v-if="review" wide @close="!busy&&(review=null)">
    <div class="row-title"><h3>核对采购方案</h3><span class="tag">{{review.distinct}} 种料号</span></div>
    <p class="hint">即将在 PartsStudio 新建「{{review.payload.name}}」。同编码会合并，预计配单量按每个编码合计。请核对型号、规格和封装。</p>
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
     <p v-if="review.quote.enteredCount" class="hint">已填 {{review.quote.enteredCount}} 行折后券前价。工作台仍按历史报价生成方案。</p>
     <p v-else-if="!review.quote.applied.length" class="hint">未计入可抵扣券。请在「立创领券」核实持券情况。</p>
     <p class="warn" v-if="reviewTest?.lost.length">未填行再降 {{reviewTest.dropPercent}}% 将失去 {{reviewTest.lost.length}} 张原券，预计要付 {{money(reviewTest.payCents)}}。点上方核价可看差额。</p>
     <p v-for="x in review.quote.lost" :key="x.key" class="warn">{{x.name}}{{x.reason}}，差 {{money(x.gapCents)}}</p>
    </section>
    <p v-if="review.blocked" class="notice bad">有明确冲突或未知起购量，请返回修改料号后再提交。</p>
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
