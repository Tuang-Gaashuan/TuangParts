<script setup>
import {computed, ref} from "vue";
import {post, upload} from "../api.js";
import {ask} from "../state.js";

const emit=defineEmits(["parsed"]);
const text=ref(""), file=ref(), rows=ref([]), busy=ref(""), error=ref(""), note=ref("");
const query=ref(""), onlyAvailable=ref(false), useAI=ref(false);
const selected=computed(()=>rows.value.filter(o=>o.picked&&!o.blocked));
const available=computed(()=>rows.value.filter(o=>!o.blocked));
const shown=computed(()=>{
  const q=query.value.trim().toLowerCase();
  return (onlyAvailable.value?available.value:rows.value).filter(o=>
    !q||[o.orderId,o.title,o.sku,o.shop,o.date].join(" ").toLowerCase().includes(q));
});
const selectable=computed(()=>shown.value.filter(o=>!o.blocked));
const allSelected=computed(()=>selectable.value.length>0&&selectable.value.every(o=>o.picked));
function toggleShown(){
  const pick=!allSelected.value;
  for(const order of selectable.value)order.picked=pick;
}

async function read(kind, source){
  if(busy.value)return;
  busy.value=kind;
  error.value="";
  try{
    const result=kind==="file"
      ? await upload("/api/taobao/orders",{file:source},{},{quiet:true})
      : await post("/api/taobao/orders",kind==="client"?{}:{text:text.value},{quiet:true});
    rows.value=result.items.map(o=>({...o,picked:!o.blocked&&o.received&&!o.needsQtyReview}));
    note.value=result.note||"";
    query.value="";
    onlyAvailable.value=false;
    useAI.value=false;
    text.value="";
  }catch(e){
    error.value=e.message+(kind==="client"?"。可改用粘贴或导入表格。":"");
  }finally{busy.value=""}
}
function readFile(event){
  const source=event.target.files[0];
  event.target.value="";
  if(source)read("file",source);
}
async function preview(){
  if(busy.value||!selected.value.length)return;
  if(useAI.value&&!await ask("将所选 "+selected.value.length+" 行的商品名称和规格发给设置中的 AI 服务识别。继续？",{okText:"发送并识别"}))return;
  busy.value="preview";
  error.value="";
  try{
    const result=await post("/api/intake/parse",{source:"orders",orders:selected.value,mode:useAI.value?"ai":"rules"},{quiet:true});
    emit("parsed",result,"orders");
  }catch(e){error.value=e.message}
  finally{busy.value=""}
}
function received(items){
  const ids=new Set(items.map(it=>it.receipt_id));
  for(const o of rows.value){
    if(ids.has(o.receipt_id))Object.assign(o,{picked:false,blocked:"已入库",duplicate:true});
  }
  query.value="";
  onlyAvailable.value=false;
  note.value="本次已入库 "+items.length+" 行，可在「最近操作」撤回。";
}
function reset(){
  rows.value=[];
  error.value=note.value="";
}
defineExpose({received});
</script>

<template>
  <section class="parse-input order-picker" :aria-busy="!!busy">
    <template v-if="!rows.length">
      <textarea v-model="text" rows="4" aria-label="淘宝购买记录" :disabled="!!busy" placeholder="粘贴「已买到的宝贝」里的订单号、商品、单价和件数，或粘贴带表头的购买明细。不需要地址和电话。" @keydown.ctrl.enter.prevent="text.trim()&&read('paste')"></textarea>
      <div class="item-toolbar">
        <button class="btn btn-blue btn-sm" :disabled="!!busy||!text.trim()" @click="read('paste')">{{busy==='paste'?'读取中…':'解析购买记录'}}</button>
        <button class="btn btn-sm" :disabled="!!busy" @click="file.click()"><svg class="ic" aria-hidden="true"><use href="#i-upload"/></svg>{{busy==='file'?'读取中…':'导入订单表格'}}</button>
        <input ref="file" type="file" hidden accept=".xlsx,.xls,.csv,.tsv,.txt" @change="readFile">
        <button class="btn btn-sm" :disabled="!!busy" @click="read('client')">{{busy==='client'?'正在读取淘宝桌面版…':'从淘宝桌面版读取'}}</button>
      </div>
      <p class="hint">支持 Excel、CSV、TSV 和 TXT。表格需有订单号、商品名称、购买数量，订单号请存为文本。可另填规格、每件数量、订单状态和退款状态。</p>
      <p class="hint">桌面版需先登录，仅读取已加载的记录。导入前可挑选商品，确认实收后才会写入当前仓库。</p>
    </template>
    <template v-else>
      <div class="item-toolbar picker-head">
        <b>共 {{rows.length}} 行</b>
        <span>可选 {{available.length}} 行 · 跳过 {{rows.length-available.length}} 行</span>
        <span class="item-toolbar-gap"></span>
        <button class="link" :disabled="!!busy" @click="reset">换一批记录</button>
      </div>
      <p v-if="note" class="hint" role="status">{{note}}</p>
      <div class="item-toolbar">
        <input v-model="query" type="search" placeholder="商品、店铺或订单号" class="stock-filter" aria-label="筛选淘宝订单">
        <label class="inline"><input type="checkbox" v-model="onlyAvailable">仅看可选</label>
        <button class="link" :disabled="!!busy||!selectable.length" @click="toggleShown">{{allSelected?'取消筛选结果':'选中筛选结果'}}</button>
        <button v-if="selected.length" class="link" :disabled="!!busy" @click="rows.forEach(o=>o.picked=false)">清空选择</button>
      </div>
      <div class="purchase-lines">
        <label v-for="(o,index) in shown" :key="index" class="purchase-line" :class="{blocked:o.blocked}">
          <input type="checkbox" :disabled="!!busy||!!o.blocked" :aria-label="'选择 '+o.title+' '+(o.sku||'')" v-model="o.picked">
          <span class="product">
            <b>{{o.title}} {{o.sku}}</b>
            <small>{{[o.shop,o.date,'#'+o.orderId].filter(Boolean).join(" · ")}}</small>
          </span>
          <span class="pack">{{o.buy_qty?o.buy_qty+' 件 × '+o.pack+' = '+o.qty:'数量待填'}}</span>
          <span class="order-tag" :class="o.blocked?'skip':o.received&&!o.needsQtyReview?'ok':'review'">
            {{o.blocked|| (o.needsQtyReview?'核对数量':o.status||'待确认收货')}}
          </span>
        </label>
        <p v-if="!shown.length" class="hint">没有符合筛选条件的商品。<button class="link" @click="query='';onlyAvailable=false">清除筛选</button></p>
      </div>
      <div class="item-toolbar">
        <span class="hint">预选已收货的商品。请核对包装数，只勾选需要入库的行。</span>
        <span class="item-toolbar-gap"></span>
        <label class="inline"><input v-model="useAI" type="checkbox" :disabled="!!busy">用 AI 识别</label>
        <button class="btn btn-blue btn-sm" :disabled="!!busy||!selected.length" @click="preview">{{busy==='preview'?'正在识别…':'核对已选 '+selected.length+' 行'}}</button>
      </div>
    </template>
    <p v-if="error" class="warn" role="alert">{{error}}</p>
  </section>
</template>

<style scoped>
.picker-head{margin-top:0}
.order-picker p{margin:6px 0 0;overflow-wrap:anywhere}
.purchase-lines{border-block:var(--separator);max-height:min(43vh,450px);overflow:auto;overscroll-behavior:contain}
.purchase-line{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;align-items:center;gap:8px 16px;padding:11px 8px;cursor:pointer;font-size:var(--fs-sm)}
.purchase-line+.purchase-line{border-top:var(--separator)}
.purchase-line:has(:checked){background:var(--accent-soft)}
.purchase-line:not(.blocked):is(:hover,:focus-within){background:var(--row-hover)}
.purchase-line.blocked{color:var(--text-3);cursor:default}
.product{display:grid;gap:4px;overflow-wrap:anywhere}
.product b{font-weight:500}
.pack{font-variant-numeric:tabular-nums}
.order-tag.review{color:var(--warn);background:var(--warn-soft)}
@container inventory (max-width:680px){
  .purchase-line{grid-template-columns:auto minmax(0,1fr) auto;gap:6px 10px;padding-inline:4px}
  .product{grid-column:2/-1}
  .pack{grid-column:2;font-size:var(--fs-xs)}
  .purchase-line input{grid-row:1/3}
  .order-picker input.stock-filter{width:100%}
}
@media(prefers-reduced-motion:no-preference){
  .purchase-line{transition:background-color .12s ease}
}
</style>
