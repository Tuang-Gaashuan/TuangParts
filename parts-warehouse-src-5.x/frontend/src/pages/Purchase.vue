<script setup>
import { ref, onMounted } from "vue";
import { get, post, openPath } from "../api.js";
import { state, toast } from "../state.js";

const status = ref(null);
const found = ref({});         // 行下标 → {items, url, note}
const busy = ref(-1);
onMounted(async () => {
  try { status.value = await get("/api/taobao/status", null, { quiet: true }); } catch { status.value = null; }
});

const kw = (it) => [it.name, it.package, it.spec].filter(Boolean).join(" ");
async function search(i) {
  busy.value = i;
  try { found.value = { ...found.value, [i]: await post("/api/taobao/search", { keyword: kw(state.cart[i]) }) }; } catch { /* 已提示 */ } finally { busy.value = -1; }
}
async function openTb(i) {
  try { await post("/api/taobao/open", { keyword: kw(state.cart[i]) }); } catch { /* 已提示 */ }
}
function remove(i) {
  state.cart.splice(i, 1);
  found.value = {};
}
const add = () => state.cart.push({ name: "", brand: "", package: "", spec: "", qty: 1 });
async function exportList() {
  try {
    const r = await post("/api/purchase/export", { items: state.cart.filter((it) => String(it.name || "").trim()) });
    toast(`已导出 ${r.count} 项`);
    openPath(r.path);
  } catch { /* 已提示 */ }
}
</script>

<template>
  <section data-kicker="08 · 淘宝采购">
    <div class="detail-head">
      <h2><svg class="ic" aria-hidden="true"><use href="#i-cart" /></svg> 淘宝采购</h2>
      <span class="count-badge">{{ state.cart.length }} 项</span>
      <span class="hint" v-if="status">淘宝客户端：{{ status.clientRunning ? "运行中" : status.path ? "未运行" : "未找到" }}</span>
      <span class="item-toolbar-gap"></span>
      <button class="btn btn-sm" type="button" @click="add">加一项</button>
      <button class="btn btn-sm btn-ghost" type="button" :disabled="!state.cart.length" @click="state.cart.splice(0); found = {}">清空</button>
      <button class="btn btn-blue btn-sm" type="button" :disabled="!state.cart.length" @click="exportList">导出采购清单</button>
    </div>
    <p class="hint">低库存和出库缺料会加到这里；清单只在本次运行中保留，导出后存到 data/采购清单。</p>
    <div class="table-wrap">
      <table class="item-table">
        <thead><tr><th>名称/型号</th><th>品牌</th><th>封装</th><th>规格</th><th>数量</th><th></th></tr></thead>
        <tbody>
          <template v-for="(it, i) in state.cart" :key="i">
            <tr>
              <td><input v-model="it.name" class="cell-input"></td><td><input v-model="it.brand" class="cell-input"></td>
              <td><input v-model="it.package" class="cell-input"></td><td><input v-model="it.spec" class="cell-input"></td>
              <td><input v-model.number="it.qty" class="cell-input" type="number" min="1" style="width:70px"></td>
              <td>
                <button class="btn btn-sm" type="button" :disabled="busy === i || !it.name" @click="search(i)">{{ busy === i ? "搜索中…" : "搜价格" }}</button>
                <button class="btn btn-sm" type="button" :disabled="!it.name" @click="openTb(i)">在淘宝打开</button>
                <button class="btn btn-sm btn-ghost" type="button" @click="remove(i)">×</button>
              </td>
            </tr>
            <tr v-if="found[i]">
              <td colspan="6" class="purchase-results">
                <span v-if="found[i].note" class="hint">{{ found[i].note }}</span>
                <div v-for="(g, j) in found[i].items.slice(0, 8)" :key="j" class="ledger-compact">¥{{ g.price }} · {{ g.sales }} · {{ g.shop }} · {{ g.title }}</div>
                <span v-if="!found[i].items.length" class="hint">没有搜到结果</span>
              </td>
            </tr>
          </template>
          <tr v-if="!state.cart.length"><td colspan="6" class="ld-empty">采购清单为空</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
