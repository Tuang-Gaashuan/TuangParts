<script setup>
import { computed, ref, nextTick } from "vue";
import { post } from "../api.js";
import { state, toast, changed, ask } from "../state.js";
import Labels from "../components/Labels.vue";
import {quantity} from "../flows.js";
import ParseInput from "../components/ParseInput.vue";
import CategoryPicker from "../components/CategoryPicker.vue";

const tab = ref("text");
const rows = ref([]);          // 预览条目 + on（是否入库）
const source = ref("text");
const reason = ref("");
const info = ref("");
const showOriginal=ref(false),unmatched=ref(false);
const needsChoice=r=>!r.sub||r.sub==="未分类";
const busy = ref(false);
const preview=ref(null);
const orders = ref([]);
const useAI=ref(false);
const orderPick = ref(new Set());
const FIELDS = [["name", "名称/型号"], ["brand", "品牌"], ["package", "封装"], ["qty", "数量"], ["spec", "规格"], ["location", "库位"], ["note", "备注"]];

function load(res, src) {
  rows.value = (res.items || []).map((it) => ({ ...it, qty:it.inferred_qty?"":it.qty, on: src === "orders" ? it.stock !== false : !it.needsQtyReview }));
  source.value = src;
  const review=rows.value.filter(it=>it.needsQtyReview).length;
  showOriginal.value=src==="orders"||review>0;unmatched.value=false;
  const parts = [`解析出 ${rows.value.length} 条`];
  const auto=rows.value.filter(it=>it.suggestedSub&&it.sub!=="未分类").length;
  if(auto)parts.push("自动归类 "+auto+" 条");
  if(review)parts.push(review+" 条数量待核对，已取消勾选。请对照原图填写实收数量，再勾选入库");
  if (res.dropped_nc) parts.push(`忽略 ${res.dropped_nc} 条不贴（NC）`);
  if (src === "orders") parts.push(`建议入库 ${rows.value.filter((r) => r.on).length} 条（${res.mode === "ai" ? "AI 判定" : "规则预判"}）`);
  if (res.note) parts.push(res.note);
  info.value = parts.join(" · ");
}
async function onParsed(res, kind) {
  if(busy.value&&kind!=="orders")return;
  if(rows.value.length&&!await ask("新预览会替换当前尚未提交的行，继续？"))return;
  load(res,kind);
  await nextTick();
  preview.value?.scrollIntoView({block:"nearest"});
}

async function readOrders() {
  busy.value = true;
  try {
    const r = await post("/api/taobao/orders");
    // 交易关闭/退款/未付款排到末尾、不可勾选，也不送去识别
    orders.value = (r.items || []).slice().sort((a, b) => (a.state !== "active") - (b.state !== "active"));
    orderPick.value = new Set(orders.value.flatMap((o, i) => (o.state === "active" ? [i] : [])));
    info.value = r.note || `读到 ${orders.value.length} 条订单`;
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
function togglePick(i) {
  const s = new Set(orderPick.value);
  s.has(i) ? s.delete(i) : s.add(i);
  orderPick.value = s;
}
async function parseOrders() {
  if(useAI.value&&!await ask("订单商品描述会交给设置中的模型服务解析，确认继续？"))return;
  busy.value = true;
  try {
    const picked = orders.value.filter((_, i) => orderPick.value.has(i));
    await onParsed(await post("/api/intake/parse", { source: "orders", orders: picked, mode:useAI.value?"ai":"rules" }), "orders");
  } catch { /* 已提示 */ } finally { busy.value = false; }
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
  if(source.value==="orders"&&!await ask("确认已实际收到所选 "+chosen.value.length+" 行，并已核对包装数量？",{okText:"确认实收"}))return;
  const uncat = chosen.value.filter((r) => !r.sub || r.sub === "未分类").length;
  if (uncat && !(await ask(`${uncat} 条没有选子分类，将进入「未分类」，之后可在库存里归类。继续？`))) return;
  busy.value = true;
  try {
    const items = chosen.value.map(({ on, stock, reason: _r, source: _s, ...it }) => it);
    await post("/api/intake/commit", { items, reason: reason.value, source: source.value });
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
    <div v-else class="parse-input">
      <div class="item-toolbar">
        <button class="btn btn-sm" type="button" :disabled="busy" @click="readOrders">读取已买订单</button>
        <button class="btn btn-blue btn-sm" type="button" :disabled="busy || !orderPick.size" @click="parseOrders">识别所选 {{ orderPick.size }} 条</button>
        <label class="inline"><input v-model="useAI" type="checkbox">用已配置的 AI 识别</label><small>需要已登录的淘宝客户端。仅在实际收货后勾选。</small>
      </div>
      <div v-if="orders.length" class="table-wrap" style="max-height:260px">
        <table>
          <thead><tr><th class="col-cb"></th><th>日期</th><th>店铺</th><th>商品</th><th>数量</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="(o, i) in orders" :key="i" :class="{ 'card-empty': o.state !== 'active' }">
              <td class="col-cb"><input type="checkbox" :checked="orderPick.has(i)" :disabled="o.state !== 'active'" @change="togglePick(i)"></td>
              <td>{{ o.date }}</td><td>{{ o.shop }}</td><td>{{ o.title }}</td><td class="ld-num">{{ o.buy_qty > 1 && o.pack > 1 ? `${o.buy_qty}件×${o.pack}` : o.qty }}</td><td>{{ o.status }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <p v-if="info" class="hint" role="status">{{ info }}</p>

    <template v-if="rows.length">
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
          <thead><tr><th class="col-cb"></th><th>子分类</th><th v-for="f in FIELDS" :key="f[0]">{{ f[1] }}</th><th v-if="showOriginal">原文</th><th></th></tr></thead>
          <tbody>
            <tr v-for="(r, i) in rows" v-show="!unmatched||needsChoice(r)" :key="i" :class="{ 'card-empty': !r.on,'row-dup':r.on&&!quantity(r.qty) }">
              <td class="col-cb"><input v-model="r.on" type="checkbox" :disabled="r.duplicate||source==='orders'&&!r.receipt_id" aria-label="选择入库"></td>
              <td data-field="子分类"><CategoryPicker v-model="r.sub" with-uncat :item="r" @update:model-value="r.manual=true"/>
              <small v-if="r.categoryReason||r.manual" class="cat-why">{{r.manual?"手动选择":r.categoryReason}}</small></td>
              <td v-for="f in FIELDS" :key="f[0]" :data-field="f[1]"><input v-model="r[f[0]]" :title="String(r[f[0]]||f[1])" @change="refreshMatch(r,f[0])" class="cell-input" :aria-label="f[1]" :aria-invalid="r.on&&((f[0]==='qty'&&!quantity(r.qty))||(f[0]==='name'&&!r.name?.trim()))" :placeholder="f[0]==='qty'?'待核对':''" :type="f[0]==='qty'?'number':'text'" min="1">
                <small v-if="f[0]==='qty'&&r.needsQtyReview&&!quantity(r.qty)" class="warn">{{r.qtyReviewReason}}</small>
              </td>
              <td v-if="showOriginal" class="cell-ro" data-field="原文" :title="r.raw">{{ r.reason ? `${r.stock ? "✓" : "✗"} ${r.reason}` : r.raw }}</td>
              <td><button class="btn btn-sm btn-ghost" type="button" title="删除这一行" @click="rows.splice(i, 1)">×</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>
