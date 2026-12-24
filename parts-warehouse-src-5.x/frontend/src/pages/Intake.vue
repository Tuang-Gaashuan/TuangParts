<script setup>
import { computed, ref, nextTick, onActivated } from "vue";
import { post } from "../api.js";
import { state, toast, changed, ask } from "../state.js";
import Labels from "../components/Labels.vue";
import {quantity} from "../flows.js";
import ParseInput from "../components/ParseInput.vue";
import OrderPicker from "../components/OrderPicker.vue";
import CategoryPicker from "../components/CategoryPicker.vue";

const tab = ref("text");
onActivated(()=>{
  if(state.intakeTab==="orders")tab.value="orders";
  state.intakeTab="";
});
const rows = ref([]);          // 预览条目 + on（是否入库）
const source = ref("text");
const reason = ref("");
const info = ref("");
const showOriginal=ref(false),unmatched=ref(false);
const needsChoice=r=>!r.sub||r.sub==="未分类";
const busy = ref(false);
const preview=ref(null);
const orderPicker=ref(null);
const reviewingOrders=computed(()=>source.value==="orders"&&rows.value.length>0);
const visibleDraft=computed(()=>rows.value.length>0&&reviewingOrders.value===(tab.value==="orders"));
const FIELDS = [["name", "名称/型号"], ["brand", "品牌"], ["package", "封装"], ["qty", "数量"], ["spec", "规格"], ["location", "库位"], ["note", "备注"]];

function load(res, src) {
  rows.value = (res.items || []).map((it) => ({ ...it, qty:it.inferred_qty?"":it.qty, on: src === "orders" ? it.stock !== false : !it.needsQtyReview }));
  source.value = src;
  const review=rows.value.filter(it=>it.needsQtyReview).length;
  showOriginal.value=src==="orders"||review>0;unmatched.value=false;
  const parts = [`解析出 ${rows.value.length} 条`];
  const auto=rows.value.filter(it=>it.suggestedSub&&it.sub!=="未分类").length;
  if(auto)parts.push("自动归类 "+auto+" 条");
  if(review)parts.push(review+" 条数量待核对，已取消勾选。请核对实收数量后再勾选");
  if (res.dropped_nc) parts.push(`忽略 ${res.dropped_nc} 条不贴（NC）`);
  if (src === "orders") parts.push(`建议入库 ${rows.value.filter((r) => r.on).length} 条（${res.mode === "ai" ? "AI 判定" : "规则预判"}）`);
  if (res.note) parts.push(res.note);
  info.value = parts.join(" · ");
}
async function onParsed(res, kind) {
  if(busy.value)return;
  if(rows.value.length&&!await ask("新预览会替换当前尚未提交的行，继续？"))return;
  tab.value=kind==="orders"?"orders":kind==="ocr"?"image":"text";
  reason.value="";
  load(res,kind);
  await nextTick();
  preview.value?.scrollIntoView({block:"nearest"});
}

async function backToOrders(){
  if(busy.value||!await ask("返回订单列表将清除本次预览中的修改。保留原始订单和选择，继续？",{okText:"返回选单"}))return;
  rows.value=[];
  info.value=reason.value="";
}

const matching=ref(0);
async function refreshMatch(row,field){
  if(row.manual||!["name","brand","spec","package"].includes(field))return;
  const stamp=(row.matchVersion||0)+1;
  row.matchVersion=stamp;
  const saved=field!=="name"&&row.suggestedSub&&row.suggestedSub===row.sub?row.suggestedSub:"";
  Object.assign(row,{sub:"未分类",categoryReason:"",suggestedSub:"",suggestions:[]});
  if(!row.name.trim())return;
  matching.value++;
  try{
    const {name,brand,package:pkg,spec,category,code}=row;
    const r=await post("/api/categories/suggest",{name,brand,package:pkg,spec,category,code},{quiet:true});
    if(row.matchVersion!==stamp||row.manual)return;
    const selected=r.sub||(!r.options.length&&saved)||"未分类";
    Object.assign(row,{sub:selected,suggestedSub:selected==="未分类"?"":selected,categoryReason:r.sub||selected==="未分类"?r.reason:"名称或规格匹配",suggestions:r.options});
  }catch{}finally{matching.value--}
}
const chosen = computed(() => rows.value.filter((r) => r.on && String(r.name || "").trim()));
async function commit() {
  if(busy.value||matching.value||!chosen.value.length)return;
  if(rows.value.some(x=>x.on&&!String(x.name||"").trim()))return toast("有勾选行缺少型号，请补齐或取消勾选","error");
  if(chosen.value.some(x=>!quantity(x.qty)))return toast("请核对数量，每个勾选行都需填写正整数","error");
  const uncat = chosen.value.filter((r) => !r.sub || r.sub === "未分类").length;
  if(reviewingOrders.value){
    const total=chosen.value.reduce((sum,r)=>sum+Number(r.qty),0);
    const note=uncat?"其中 "+uncat+" 行将进入「未分类」。":"";
    if(!await ask("已选 "+chosen.value.length+" 行，共 "+total.toLocaleString("zh-CN")+" 件。"+note+"请确认实物已到齐，包装和数量核对无误。每行订单只能登记一次。",{okText:"确认实收"}))return;
  }else if (uncat && !(await ask(`${uncat} 条没有选子分类，将进入「未分类」，之后可在库存里归类。继续？`))) return;
  busy.value = true;
  try {
    const items = chosen.value.map(({ on, stock, reason: _r, source: _s, ...it }) => it);
    await post("/api/intake/commit", { items, reason: reason.value, source: source.value });
    if(reviewingOrders.value)orderPicker.value.received(items);
    toast(`已入库 ${items.length} 条 · 可在「最近操作」撤回`);
    rows.value = [];
    info.value = "";
    reason.value = "";
    changed();
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
const addRow = () => {
  if(!rows.value.length) source.value="text";
  rows.value.push({ name: "", brand: "", package: "", qty: "1", spec: "", location: "", note: "", raw: "", sub: "", on: true });
  nextTick(()=>preview.value?.querySelector("tbody tr:last-child .cell-input")?.focus());
};
function fixNext(){
  unmatched.value=false;
  nextTick(()=>preview.value?.querySelector("tr.row-dup input[type=number],tr input[aria-invalid=true]")?.focus());
}
</script>

<template>
  <section class="intake-page" data-kicker="03 · 入库">
    <div class="detail-head">
      <h2><svg class="ic" aria-hidden="true"><use href="#i-box-in" /></svg> 入库</h2>
      <div class="mode-seg">
        <button type="button" :class="{ active: tab === 'text' }" @click="tab = 'text'">文本与表格</button>
        <button type="button" :class="{active:tab==='image'}" @click="tab='image'">标签识别</button>
        <button type="button" :class="{ active: tab === 'orders' }" @click="tab = 'orders'">淘宝已买订单</button>
      </div>
    </div>

    <ParseInput v-show="tab === 'text'" @parsed="onParsed" />
    <Labels v-if="tab==='image'" @parsed="onParsed"/>
    <div v-else-if="tab==='text'" class="actions breathing"><button class="btn btn-sm" v-if="!rows.length" @click="addRow">＋ 手动录入</button><small>可选 XLSX、XLS、CSV、TSV 或 TXT。留空的数量需手动核对。</small></div>
    <OrderPicker ref="orderPicker" v-show="tab==='orders'&&!reviewingOrders" @parsed="onParsed"/>
    <div v-if="tab==='orders'&&reviewingOrders" class="item-toolbar">
      <button class="link" type="button" :disabled="busy" @click="backToOrders">← 返回选单</button>
      <b>核对实收</b>
      <span class="hint">数量为购买件数 × 每件数量，可直接修改为实收总数。仅勾选已收到的物料。</span>
    </div>

    <p v-if="info&&visibleDraft" class="hint" role="status">{{ info }}</p>
    <p v-if="rows.length&&!visibleDraft" class="hint">「{{reviewingOrders?'淘宝已买订单':source==='ocr'?'标签识别':'文本与表格'}}」有未提交的预览，生成新预览时可选择是否替换。</p>

    <template v-if="visibleDraft">
      <div class="item-toolbar">
        <span class="count-badge">将入库 {{ chosen.length }} / {{ rows.length }}</span>
        <button v-if="source!=='orders'" class="btn btn-sm" type="button" @click="addRow">加一行</button>
        <button v-if="rows.some(x=>x.on&&(!x.name?.trim()||!quantity(x.qty)))" class="link warn" @click="fixNext">定位未填项 →</button>
        <label class="inline" v-if="rows.some(needsChoice)||unmatched"><input type="checkbox" v-model="unmatched">只看待归类 {{rows.filter(needsChoice).length}}</label>
        <label class="inline"><input type="checkbox" v-model="showOriginal">显示原文</label>
        <span class="item-toolbar-gap"></span>
        <input v-model="reason" placeholder="入库原因（可选）" style="width:200px">
        <button class="btn btn-blue btn-sm" type="button" :disabled="busy || !!matching || !chosen.length" @click="commit">{{matching?"正在匹配…":unmatched?"确认入库全部已选 "+chosen.length+" 条":"确认入库"}}</button>
      </div>
      <div class="table-wrap" ref="preview" :inert="busy">
        <table class="item-table intake-preview">
          <thead><tr><th class="col-cb"></th><th>子分类</th><th v-for="f in FIELDS" :key="f[0]">{{ f[1] }}</th><th v-if="showOriginal&&!reviewingOrders">原文</th><th></th></tr></thead>
          <tbody>
            <tr v-for="(r, i) in rows" v-show="!unmatched||needsChoice(r)" :key="i" :class="{ 'card-empty': !r.on,'row-dup':r.on&&!quantity(r.qty) }">
              <td class="col-cb"><input v-model="r.on" type="checkbox" :disabled="!!r.blocked||r.duplicate||source==='orders'&&!r.receipt_id" aria-label="选择入库"></td>
              <td data-field="子分类"><CategoryPicker v-model="r.sub" with-uncat :item="r" @update:model-value="r.manual=true"/>
              <small v-if="r.categoryReason||r.manual" class="cat-why">{{r.manual?"手动选择":r.categoryReason}}</small></td>
              <td v-for="f in FIELDS" :key="f[0]" :data-field="f[1]"><input v-model="r[f[0]]" :title="String(r[f[0]]||f[1])" @change="refreshMatch(r,f[0])" class="cell-input" :aria-label="f[1]" :aria-invalid="r.on&&((f[0]==='qty'&&!quantity(r.qty))||(f[0]==='name'&&!r.name?.trim()))" :placeholder="f[0]==='qty'?'待核对':''" :type="f[0]==='qty'?'number':'text'" min="1">
                <small v-if="f[0]==='qty'&&r.needsQtyReview&&!quantity(r.qty)" class="warn">{{r.qtyReviewReason}}</small>
                <small v-if="f[0]==='qty'&&r.order?.buy_qty" class="cat-why">{{r.order.buy_qty}} 件 × {{r.order.pack}}</small>
                <template v-if="f[0]==='name'&&r.order">
                  <small v-if="showOriginal" class="order-detail">{{r.raw}}</small>
                  <small class="order-detail" :class="{warn:!r.stock}">{{r.reason}}</small>
                </template>
              </td>
              <td v-if="showOriginal&&!reviewingOrders" class="cell-ro" data-field="原文" :title="r.raw">{{ r.reason || r.raw }}</td>
              <td><button class="btn btn-sm btn-ghost" type="button" title="删除这一行" @click="rows.splice(i, 1)">×</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.order-detail{display:block;white-space:normal;overflow-wrap:anywhere;margin:3px 4px}
</style>
