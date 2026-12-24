<script setup>
import { computed, ref, nextTick } from "vue"
import { openPath, post } from "../../api.js"
import { state, go, ask, toast, findFriend } from "../../state.js"
import { markCart, flushCart, number, quantity } from "../../flows.js"
import { openMarket } from "../../market.js"
import { sourceTotal, resizeSources } from "../../cartSources.js"
import { codeOK, readyRow } from "./proposal.js"
import PricedBatch from "../../components/PricedBatch.vue"
import BomWorkflow from "../../components/BomWorkflow.vue"
import PartLookup from "./PartLookup.vue"

defineProps({studio:Object, status:Object, cartError:String})
const emit = defineEmits(["review", "covered", "staged", "savedOrder", "reload"])
const busy = defineModel("busy", {type:String})
const name = defineModel("name", {type:String})
const removed = defineModel("removed", {type:Object})
const cartTable = ref(null), workflowRef = ref(null), lookupDialog = ref(null)
const openFile = () => workflowRef.value?.openWith("file")
const openCart = () => workflowRef.value?.openWith("cart")
defineExpose({openFile,openCart,closeLookup:()=>lookupDialog.value?.close()})

const unmatched=computed(()=>state.cart.filter(x=>!x.code&&x.name?.trim()&&quantity(x.qty)).length);
const remaining=computed(()=>state.cart.filter(it=>!readyRow(it)).length);
const canStage=computed(()=>state.cart.length&&!remaining.value);
const workflowBusy=computed(()=>!!busy.value&&busy.value!=="status")
const missingFields=computed(()=>{
 const codes=state.cart.filter(it=>!codeOK(it)).length
 const amounts=state.cart.filter(it=>!quantity(it.qty)).length
 return [codes && `${codes} 行需核对立创 C 编码`,amounts && `${amounts} 行需填写正整数数量`].filter(Boolean).join("，")
})
const placeholder=it=>(!it.qty||Number(it.qty)===1)&&!it.sources?.length&&
 ![it.name,it.spec,it.package,it.brand,it.code,it.confirmedModel].some(x=>x?.trim());
const total=computed(()=>state.cart.reduce((n,it)=>n+(!placeholder(it)&&quantity(it.qty)?Number(it.qty):0),0));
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
const saved=computed(()=>!state.cartReady?"加载中":state.cartConflict?"需处理冲突":state.cartBusy?"保存中":state.cartDirty?"未保存":"已保存到本机");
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
 if(!state.cartDirty||await ask("丢弃本页未保存的修改，重新读取已保存清单？"))emit("reload");
}
async function exportList(){
 if(!await flushCart())return;
 try{
   const r=await post("/api/purchase/export",{items:state.cart.filter(it=>it.name.trim()||it.code)});
   toast("已导出 "+r.count+" 项");
   if(state.page==="purchase" && cartTable.value?.isConnected)openPath(r.path);
 }catch{}
}
</script>

<template>
  <div class="actions breathing">
    <button class="btn btn-sm" :disabled="!state.cartReady||!!busy" @click="add">＋ 添加一行</button>
    <button v-if="unmatched" class="btn btn-sm" :disabled="!studio||!!busy||state.cartConflict" @click="lookupDialog.openBatch()">批量匹配料号</button>
    <button class="btn btn-sm" @click="openMarket()"><svg class="ic"><use href="#i-ticket"/></svg>用券试算</button>
    <BomWorkflow ref="workflowRef" compact highlight :disabled="workflowBusy" :studio-ready="!!studio"
      :studio-connection="studio?.connection" :plan-name="name" @applied="flushCart"
      @staged="emit('staged',$event)" @saved-order="emit('savedOrder',$event)"/>
    <PricedBatch v-if="state.cart.length" compact :disabled="!!busy&&busy!=='status'" @cart-reloaded="flushCart" @stage-covered="emit('covered',$event)"/>
    <button class="btn btn-sm" :disabled="!state.cart.length" @click="exportList">导出清单</button>
    <button class="btn btn-sm" @click="go('intake',{intakeTab:'orders'})">导入淘宝订单</button>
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
        <button class="link" :disabled="!!busy||!studio||state.cartConflict" @click="lookupDialog.lookup(it)">匹配</button></div></td>
        <td data-caption=""><div class="actions">
          <button class="link" :disabled="!it.name" @click="findFriend(it,it.qty)">找好友</button>
          <button class="link" :disabled="!!busy||!it.name" @click="lookupDialog.tb(it)">淘宝比价</button>
          <button class="iconbtn" :aria-label="'移除 '+(it.name||it.code||'空行')" title="移除" @click="removeAt(i)">×</button>
        </div></td>
      </tr></tbody>
    </table>
  </div>
  <div v-else-if="!state.cartReady" class="panel blank" role="status">{{cartError||"正在读取采购清单…"}}</div>
  <div v-else class="panel blank"><svg class="ic"><use href="#i-cart"/></svg><b>采购清单为空</b><p>可以直接上传 BOM 跑智能配单，也可以从缺料核对或补货提醒加入。</p>
    <div class="actions"><button class="btn btn-sm btn-blue" @click="workflowRef?.openWith('file')">上传 BOM 智能配单</button><button class="link" @click="go('outbound')">去核料 →</button><button class="link" @click="go('lowstock')">去补货 →</button></div>
  </div>
  <div v-if="state.cart.length" class="sheet breathing">
    <div class="actions wf-entry"><input v-model="name" class="grow" maxlength="64" placeholder="新项目名称（默认 TuangParts 缺料）" aria-label="采购项目名称">
      <button class="btn btn-blue" aria-describedby="studio-submit-hint"
        :disabled="workflowBusy||!state.cartReady||state.cartConflict" @click="workflowRef?.openWith('cart')">用 BOM 智能配单</button>
      <button class="btn" aria-describedby="studio-submit-hint" :disabled="!!busy||!canStage||!studio||state.cartConflict" @click="emit('review')">{{busy==='review'?'核对料号…':busy==='stage'?'正在生成方案…':'提交至 PartsStudio'}}</button>
    </div>
    <p id="studio-submit-hint" class="hint">
      <template v-if="state.cartConflict">请先核对另一窗口的修改。</template>
      <template v-else>
        <template v-if="remaining">{{missingFields}}。<button class="link" @click="nextIssue">定位第一项</button>　</template>
        <template v-if="!studio">{{busy==='status'?'正在连接工作台…':'请先在页首重新连接 PartsStudio。'}}</template>
        <template v-else>智能配单可先核价已填项，缺码行保留待补。PartsStudio 仅接收目录内的料号，报价和库存请以商城为准。</template>
      </template>
    </p>
  </div>
  <p class="hint"><button class="link" @click="go('intake',{intakeTab:'orders'})">导入淘宝订单 →</button>　淘宝客户端{{status?.clientRunning?"运行中":status?.path?"未运行":"未连接"}} · 仅点击比价时查询商品。导出文件保存在当前仓库的「采购清单」目录。</p>
  <PartLookup ref="lookupDialog" v-model:busy="busy" @workflow="workflowRef?.openWith('cart')"/>
</template>

<style scoped>
.wf-entry .grow {flex:1 1 240px; min-width:0}
@container purchase (max-width:560px) {
  .wf-entry .grow {flex-basis:100%}
  .wf-entry .btn {flex:1 1 auto; padding-inline:10px}
}
</style>
