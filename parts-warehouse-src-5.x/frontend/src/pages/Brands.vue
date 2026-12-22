<script setup>
import { computed, ref, watch } from "vue";
import { get, post, openPath } from "../api.js";
import { state, locate } from "../state.js";

const brands = ref([]);
const stats = ref({});
const q = ref("");
const cur = ref(null);         // {brand, items, aliases}
async function load() {
  try {
    const r = await get("/api/brands");
    brands.value = r.brands; stats.value = r.stats;
    if (cur.value) show(cur.value.brand);
  } catch { /* 已提示 */ }
}
watch(() => state.dataVersion, load, { immediate: true });

const shown = computed(() => {
  const k = q.value.trim().toLowerCase();
  return k ? brands.value.filter((b) => [b.brand, ...b.aliases].some((x) => x.toLowerCase().includes(k))) : brands.value;
});
async function show(brand) {
  try { cur.value = await get("/api/brands/detail", { brand }); } catch { /* 已提示 */ }
}
async function exportTo(path) {
  try { openPath((await post(path)).path); } catch { /* 已提示 */ }
}
</script>

<template>
  <section data-kicker="07 · 品牌库">
    <template v-if="!cur">
      <div class="detail-head">
        <h2><svg class="ic" aria-hidden="true"><use href="#i-tag" /></svg> 品牌库</h2>
        <span class="count-badge">{{ stats.brand_count || 0 }} 个品牌 · {{ stats.item_count || 0 }} 种 · 无品牌 {{ stats.no_brand || 0 }}</span>
        <input v-model="q" placeholder="筛选品牌" style="width:160px">
        <button class="btn btn-sm" type="button" @click="exportTo('/api/brands/export')">导出 Excel</button>
        <button class="btn btn-sm" type="button" @click="exportTo('/api/brands/catalog')">生成品牌目录</button>
      </div>
      <div class="card-grid">
        <div v-for="b in shown" :key="b.brand" class="card" role="button" tabindex="0" @click="show(b.brand)" @keydown.enter="show(b.brand)">
          <div class="card-icon">{{ b.brand.slice(0, 2) }}</div>
          <div class="card-name">{{ b.brand }}</div>
          <div class="card-count">{{ b.count }} 种 · {{ b.total_qty }} 件</div>
          <div class="card-count" :title="b.business">{{ b.business }}</div>
          <div v-if="b.aliases.length"><span v-for="a in b.aliases" :key="a" class="alias-badge">{{ a }}</span></div>
        </div>
      </div>
    </template>
    <template v-else>
      <div class="detail-head">
        <button class="btn btn-sm" type="button" @click="cur = null"><svg class="ic" aria-hidden="true"><use href="#i-arrow-left" /></svg> 返回</button>
        <h2>{{ cur.brand }}</h2>
        <span class="count-badge">{{ cur.items.length }} 种</span>
        <span v-for="a in cur.aliases" :key="a" class="alias-badge">{{ a }}</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>分类</th><th>子分类</th><th>名称/型号</th><th>封装</th><th>数量</th><th>库位</th><th>规格</th></tr></thead>
          <tbody>
            <tr v-for="it in cur.items" :key="it.subcat + it.key.join('|')" style="cursor:pointer" @click="locate({sub:it.subcat,key:it.key})">
              <td>{{ it.owner }}</td><td>{{ it.subcat }}</td><td>{{ it.name }}</td><td>{{ it.package }}</td>
              <td class="ld-num">{{ it.qty }}</td><td>{{ it.location }}</td><td>{{ it.spec }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>
