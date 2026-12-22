<script setup>
import { onMounted, ref, watch } from "vue";
import { get } from "../api.js";
import { state, go } from "../state.js";

const q = ref(state.q || "");
const res = ref(null);
const input = ref(null);
let timer = 0;
async function run() {
  const kw = q.value.trim();
  if (!kw) return (res.value = null);
  try { res.value = await get("/api/search", { q: kw }); } catch { /* 已提示 */ }
}
watch(() => state.q, (v) => (q.value = v));
watch(q, () => { clearTimeout(timer); timer = setTimeout(run, 250); });
watch(() => state.dataVersion, run);
onMounted(() => { run(); input.value?.focus(); });
</script>

<template>
  <section class="workspace-search-page" data-kicker="11 · 全库搜索">
    <div class="workspace-search-page-head"><div><h1>全库搜索</h1><p>搜索名称、型号、品牌、封装、库位、规格和备注。</p></div></div>
    <input ref="input" v-model="q" class="workspace-search-input" type="search" placeholder="搜索元件、品牌、型号或库位" autocomplete="off" aria-label="搜索关键词">
    <div class="workspace-search-state">{{ !q.trim() ? "输入关键词开始搜索" : res ? `找到 ${res.total} 条${res.total > 200 ? "（只显示前 200 条）" : ""}` : "搜索中…" }}</div>
    <div v-if="res" class="workspace-search-results">
      <button v-for="it in res.items" :key="it.sub + it.key.join('|')" class="workspace-search-result" type="button" @click="go('browse', { sub: it.sub })">
        <span class="workspace-search-result-main"><b>{{ it.name }}</b><span>{{ [it.brand, it.package, it.spec].filter(Boolean).join(" · ") }}</span></span>
        <span class="workspace-search-result-meta">{{ it.cat ? it.cat + " / " : "" }}{{ it.sub }} · 数量 {{ it.qty || "—" }}{{ it.location ? " · " + it.location : "" }}</span>
      </button>
    </div>
  </section>
</template>
