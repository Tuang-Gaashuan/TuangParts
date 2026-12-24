<script setup>
import { computed, ref } from "vue";
import { useActiveLoad } from "../composables/useActiveLoad.js";
import { get, post, openPath } from "../api.js";
import { state, locate, inventory } from "../state.js";

const brands = ref([]);
const stats = ref({});
const q = ref("");
const cur = ref(null);         // {brand, items, aliases}
const filter=ref(""),loading=ref(false),failure=ref(""),exporting=ref("");
const detail=computed(()=>cur.value?.items.filter(it=>filter.value.trim().toLowerCase().split(/\s+/).every(
  term=>[it.name,it.spec,it.location,it.package,it.subcat].join(" ").toLowerCase().includes(term)))||[]);
const selected=ref("");
const load = useActiveLoad([() => state.dataVersion], async (_, previous, current) => {
  loading.value=true;failure.value="";
  try {
    const r = await get("/api/brands",null,{quiet:true});
    if(!current())return;
    brands.value = r.brands; stats.value = r.stats;
  } catch(e){if(current())failure.value=e.message;return false}
  finally{if(current())loading.value=false}
}, {enabled:()=>!selected.value});
function back(){
  selected.value=""; cur.value=null; loading.value=false; failure.value="";
}

const shown = computed(() => {
  const k = q.value.trim().toLowerCase();
  return k ? brands.value.filter((b) => [b.brand, ...b.aliases].some((x) => x.toLowerCase().includes(k))) : brands.value;
});
function show(brand) {
  if(selected.value!==brand)filter.value="";
  selected.value=brand;
  reloadDetail();
}
const reloadDetail = useActiveLoad([selected, () => state.dataVersion], async ([brand], previous, current) => {
  loading.value=true;failure.value="";
  try {
    const data=await get("/api/brands/detail",{brand},{quiet:true});
    if(!current())return;
    cur.value=data;
  }catch(e){if(current())failure.value=e.message;return false}
  finally{if(current())loading.value=false}
}, {enabled:()=>!!selected.value});
async function exportTo(path) {
  if(exporting.value)return;
  exporting.value=path;
  try { await openPath((await post(path)).path); } catch {} finally{exporting.value=""}
}
</script>

<template>
  <section class="brands-page" data-kicker="07 · 品牌库" :aria-busy="loading">
    <div v-if="failure" class="notice bad" role="alert">{{failure}} <button class="link" @click="selected?reloadDetail():load()">重试</button></div>
    <template v-if="!cur">
      <div class="detail-head">
        <h2><svg class="ic" aria-hidden="true"><use href="#i-tag" /></svg> 品牌库</h2>
        <span v-if="!failure&&(!loading||brands.length)" class="count-badge">{{ stats.brand_count || 0 }} 个品牌 · {{ stats.item_count || 0 }} 种 · 无品牌 {{ stats.no_brand || 0 }}</span>
        <input v-model="q" class="stock-filter" type="search" aria-label="筛选品牌或别名" placeholder="筛选品牌或别名" @keydown.enter="!$event.isComposing&&shown.length===1&&show(shown[0].brand)">
        <button class="btn btn-sm" type="button" :disabled="!!exporting||loading||!brands.length" @click="exportTo('/api/brands/export')">导出 Excel</button>
        <button class="btn btn-sm" type="button" :disabled="!!exporting||loading||!brands.length" @click="exportTo('/api/brands/catalog')">生成品牌目录</button>
      </div>
      <p v-if="loading&&!brands.length" role="status" class="hint">正在读取品牌…</p>
      <p v-if="exporting" role="status" class="hint">正在导出全部品牌…</p>
      <div v-if="!failure&&!loading&&!shown.length" class="blank panel">
        <b>{{q?'没有匹配的品牌或别名':'尚无已填写品牌的库存'}}</b>
        <button class="link" v-if="q" @click="q=''">清除筛选</button>
        <button class="link" v-else @click="inventory()">去库存补充品牌</button>
      </div>
      <div v-else class="card-grid">
        <button type="button" v-for="b in shown" :key="b.brand" class="card" @click="show(b.brand)">
          <div class="card-icon">{{ b.brand.slice(0, 2) }}</div>
          <div class="card-name">{{ b.brand }}</div>
          <div class="card-count">{{ b.count }} 种 · {{ b.total_qty }} 件</div>
          <div class="card-count" :title="b.business">{{ b.business }}</div>
          <div v-if="b.aliases.length"><span v-for="a in b.aliases" :key="a" class="alias-badge">{{ a }}</span></div>
        </button>
      </div>
    </template>
    <template v-else>
      <div class="detail-head">
        <button class="btn btn-sm" type="button" @click="back"><svg class="ic" aria-hidden="true"><use href="#i-arrow-left" /></svg> 返回</button>
        <h2>{{ cur.brand }}</h2>
        <span class="count-badge">{{ detail.length }} / {{cur.items.length}} 种</span>
        <input type="search" class="stock-filter" v-model="filter" aria-label="筛选品牌物料" placeholder="型号、规格或库位">
        <span v-for="a in cur.aliases" :key="a" class="alias-badge">{{ a }}</span>
      </div>
      <p v-if="loading&&!detail.length" role="status">正在更新品牌库存…</p>
      <div v-else-if="!detail.length" class="blank panel">没有匹配的库存 <button v-if="filter" class="link" @click="filter=''">清除筛选</button></div>
      <div v-else-if="!failure" class="table-wrap" :inert="loading">
        <table>
          <thead><tr><th>分类</th><th>子分类</th><th>名称/型号</th><th>封装</th><th>数量</th><th>库位</th><th>规格</th></tr></thead>
          <tbody>
            <tr v-for="it in detail" :key="it.subcat + it.key.join('|')" style="cursor:pointer" @click="locate({sub:it.subcat,key:it.key})">
              <td>{{ it.owner }}</td><td>{{ it.subcat }}</td><td><button class="link" type="button" @click.stop="locate({sub:it.subcat,key:it.key})">{{it.name}}</button></td><td>{{ it.package }}</td>
              <td class="ld-num">{{ it.qty }}</td><td>{{ it.location }}</td><td>{{ it.spec }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>
