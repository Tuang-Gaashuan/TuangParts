<script setup>
// 库存：一级分类卡片 → 子分类卡片 → 元件表；未分类单独一张。
import { computed, ref, watch } from "vue";
import { get } from "../api.js";
import { state } from "../state.js";
import ItemTable from "../components/ItemTable.vue";

const data = ref(null);
const cat = ref(null);   // 当前一级分类 key

async function load() {
  try { data.value = await get("/api/categories"); } catch { /* 已提示 */ }
}
watch(() => state.dataVersion, load, { immediate: true });

const card = computed(() => data.value?.cards.find((c) => c.key === cat.value));
const ownerName = computed(() => state.sub === "未分类" ? "" : data.value?.cards.find((c) => c.key === cat.value)?.name);

function back() {
  if (state.sub) state.sub = "";
  else cat.value = null;
}
</script>

<template>
  <section class="browse-page" data-kicker="02 · 库存">
    <div class="detail-head">
      <button v-if="cat || state.sub" class="btn btn-ghost btn-sm" type="button" @click="back"><svg class="ic" aria-hidden="true"><use href="#i-arrow-left" /></svg> 返回</button>
      <h2>
        <template v-if="state.sub">{{ ownerName ? ownerName + " / " : "" }}{{ state.sub }}</template>
        <template v-else-if="card">{{ card.name }}</template>
        <template v-else>库存分类</template>
      </h2>
      <span v-if="!state.sub && !cat && data" class="count-badge">{{ data.total }} 种元件</span>
    </div>

    <ItemTable v-if="state.sub" :sub="state.sub" />

    <div v-else-if="card" class="card-grid">
      <div v-for="s in card.subs" :key="s.name" class="card" :class="{ 'card-empty': !s.count }" role="button" tabindex="0"
           @click="state.sub = s.name" @keydown.enter="state.sub = s.name">
        <div class="card-icon">{{ s.name[0] }}</div>
        <div class="card-name">{{ s.name }}</div>
        <div class="card-count">{{ s.count }} 种元器件</div>
      </div>
    </div>

    <div v-else-if="data" class="card-grid">
      <div v-if="data.uncat" class="card card-warn" role="button" tabindex="0" @click="state.sub = '未分类'" @keydown.enter="state.sub = '未分类'">
        <svg class="card-glyph" aria-hidden="true"><use href="#i-cat-unclassified" /></svg>
        <div class="card-name">未分类</div>
        <div class="card-count">{{ data.uncat }} 条待归类</div>
      </div>
      <div v-for="c in data.cards" :key="c.key" class="card" :class="{ 'card-empty': !c.count }" role="button" tabindex="0"
           @click="cat = c.key" @keydown.enter="cat = c.key">
        <svg class="card-glyph" aria-hidden="true"><use :href="'#i-cat-' + c.key" /></svg>
        <div class="card-name">{{ c.name }}</div>
        <div class="card-count">{{ c.count }} 种元器件</div>
      </div>
    </div>
  </section>
</template>
