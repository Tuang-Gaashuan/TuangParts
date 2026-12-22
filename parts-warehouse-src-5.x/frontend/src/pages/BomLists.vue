<script setup>
import { ref, watch } from "vue";
import { get, post } from "../api.js";
import { state, toast, go, ask } from "../state.js";

const items = ref([]);
const copies = ref({});
async function load() {
  try { items.value = (await get("/api/boms")).items; } catch { /* 已提示 */ }
}
watch(() => state.dataVersion, load, { immediate: true });

async function open(b) {
  try {
    const r = await post("/api/boms/prepare", { id: b.id, copies: copies.value[b.id] || 1 });
    state.bom = { id: b.id, ...r };
    go("outbound");
  } catch { /* 已提示 */ }
}
async function del(b) {
  if (!(await ask(`删除 BOM 清单「${b.name}」？（只删清单，不动库存）`, { danger: true, okText: "删除" }))) return;
  try { await post("/api/boms/delete", { id: b.id }); toast("已删除"); load(); } catch { /* 已提示 */ }
}
</script>

<template>
  <section data-kicker="05 · BOM 清单">
    <div class="detail-head">
      <h2><svg class="ic" aria-hidden="true"><use href="#i-list" /></svg> BOM 清单</h2>
      <span class="count-badge">{{ items.length }} 份</span>
      <button class="btn btn-sm" type="button" @click="go('outbound')">新建（出库页解析后保存）</button>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>名称</th><th>来源</th><th>条目</th><th>更新时间</th><th>套数</th><th></th></tr></thead>
        <tbody>
          <tr v-for="b in items" :key="b.id">
            <td>{{ b.name }}</td><td>{{ b.source }}</td><td class="ld-num">{{ b.count }}</td><td>{{ (b.updated_at || b.created_at || "").slice(0, 16).replace("T", " ") }}</td>
            <td><input v-model.number="copies[b.id]" type="number" min="1" placeholder="1" style="width:64px"></td>
            <td>
              <button class="btn btn-blue btn-sm" type="button" @click="open(b)">打开出库</button>
              <button class="btn btn-sm btn-ghost" type="button" @click="del(b)">删除</button>
            </td>
          </tr>
          <tr v-if="!items.length"><td colspan="6" class="ld-empty">还没有保存的清单</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
