<script setup>
import { reactive, ref, watch } from "vue";
import { get, post } from "../api.js";
import { state, ask, toast, changed } from "../state.js";
import LedgerList from "../components/LedgerList.vue";

const f = reactive({ start: "", end: "", action: "" });
const records = ref([]);
const ACTIONS = ["入库", "出库", "调整", "删除", "移动", "导入数据包", "撤回", "取消撤回"];

async function load() {
  try { records.value = (await get("/api/ledger", { ...f, limit: 500 })).records; } catch { /* 已提示 */ }
}
watch(() => state.dataVersion, load, { immediate: true });

async function clear() {
  if (!await ask("清空账本？会先打包备份到 data/backups，清空后之前的操作都不能再撤回。", { okText: "清空", danger: true })) return;
  try {
    toast((await post("/api/ledger/clear")).message);
    changed();
  } catch { /* 已提示 */ }
}
</script>

<template>
  <section class="ledger-page" data-kicker="09 · 出入账本">
    <div class="detail-head"><h2><svg class="ic" aria-hidden="true"><use href="#i-receipt" /></svg> 出入账本</h2><span class="count-badge">{{ records.length }} 条</span></div>
    <div class="ledger-tools">
      <label>开始 <input v-model="f.start" type="date"></label>
      <label>结束 <input v-model="f.end" type="date"></label>
      <select v-model="f.action" aria-label="操作类型">
        <option value="">全部记录</option>
        <option v-for="a in ACTIONS" :key="a" :value="a">{{ a }}</option>
      </select>
      <button class="btn btn-blue" type="button" @click="load"><svg class="ic" aria-hidden="true"><use href="#i-search" /></svg> 查询</button>
      <button class="btn btn-ghost" type="button" @click="clear"><svg class="ic" aria-hidden="true"><use href="#i-trash" /></svg> 清空账本</button>
    </div>
    <LedgerList :records="records" />
  </section>
</template>
