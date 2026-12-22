<script setup>
import { ref, watch } from "vue";
import { get } from "../api.js";
import { state, go } from "../state.js";

const threshold = ref(10);
const items = ref([]);
async function load() {
  try { items.value = (await get("/api/lowstock", { threshold: threshold.value })).items; } catch { /* 已提示 */ }
}
watch(() => state.dataVersion, load, { immediate: true });

function buy() {
  state.cart = items.value.map((it) => ({ name: it.name, brand: it.brand, package: it.package, spec: it.spec, qty: Math.max(1, it.threshold - it.qty) }));
  go("purchase");
}
</script>

<template>
  <section data-kicker="06 · 低库存">
    <div class="detail-head">
      <h2><svg class="ic" aria-hidden="true"><use href="#i-alert" /></svg> 低库存</h2>
      <span class="count-badge">{{ items.length }} 种</span>
      <label class="ledger-tools-inline">默认阈值 <input v-model.number="threshold" type="number" min="1" style="width:72px" @change="load"></label>
      <button class="btn btn-blue btn-sm" type="button" :disabled="!items.length" @click="buy"><svg class="ic" aria-hidden="true"><use href="#i-cart" /></svg> 全部加入采购</button>
    </div>
    <p class="hint">单片机阈值固定为 2，工具类不提醒；其余用上面的默认阈值。</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>分类</th><th>子分类</th><th>名称/型号</th><th>品牌</th><th>封装</th><th>数量</th><th>阈值</th><th>库位</th></tr></thead>
        <tbody>
          <tr v-for="it in items" :key="it.sub + it.key.join('|')" style="cursor:pointer" @click="go('browse', { sub: it.sub })">
            <td>{{ it.cat }}</td><td>{{ it.sub }}</td><td>{{ it.name }}</td><td>{{ it.brand }}</td><td>{{ it.package }}</td>
            <td class="ld-num">{{ it.qty }}</td><td class="ld-num">{{ it.threshold }}</td><td>{{ it.location }}</td>
          </tr>
          <tr v-if="!items.length"><td colspan="8" class="ld-empty">没有低于阈值的元件</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
