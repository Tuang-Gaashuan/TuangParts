<script setup>
import { ref, watch } from "vue";
import { get } from "../api.js";
import { state, go } from "../state.js";

const d = ref(null);
async function load() {
  try { d.value = await get("/api/dashboard"); } catch { /* 已提示 */ }
}
watch(() => state.dataVersion, load, { immediate: true });
const time = (t) => String(t || "").replace("T", " ").slice(5, 16);
const signed = (n) => (n > 0 ? "+" + n : String(n || 0));
</script>

<template>
  <section class="workspace-home" data-kicker="01 · 工作区">
    <div class="workspace-page-head">
      <div><h1>库存总览</h1><p>本地元器件库存与最近操作。</p></div>
      <button class="workspace-search" type="button" @click="go('search', { q: '' })"><span>⌕</span><span>搜索型号、品牌、库位</span><kbd>Ctrl K</kbd></button>
    </div>
    <template v-if="d">
      <div class="workspace-metrics">
        <div class="workspace-metric"><span>库存条目</span><strong>{{ d.stats.kinds }}</strong><small>{{ d.stats.subs }} 个子分类</small></div>
        <div class="workspace-metric"><span>库存总数量</span><strong>{{ d.stats.qty }}</strong><small>件</small></div>
        <div class="workspace-metric workspace-metric-attention" role="button" tabindex="0" style="cursor:pointer" @click="go('lowstock')">
          <span>低库存提醒</span><strong>{{ d.low_count }}</strong><small>点击查看</small>
        </div>
        <div class="workspace-metric" role="button" tabindex="0" style="cursor:pointer" @click="go('browse', { sub: '未分类' })">
          <span>未分类</span><strong>{{ d.stats.uncat }}</strong><small>条待归类</small>
        </div>
      </div>
      <div class="workspace-dashboard-grid">
        <section class="workspace-panel workspace-inventory-panel">
          <div class="workspace-panel-head"><div><h2>低库存</h2><p>数量低于阈值的元件</p></div></div>
          <div class="workspace-inventory-table-wrap">
            <table class="workspace-inventory-table">
              <thead><tr><th>分类</th><th>名称 / 型号</th><th>品牌</th><th>数量</th><th>库位</th></tr></thead>
              <tbody>
                <tr v-for="it in d.low" :key="it.sub + it.key.join('|')" style="cursor:pointer" @click="go('browse', { sub: it.sub })">
                  <td>{{ it.sub }}</td><td class="workspace-mpn">{{ it.name }}</td><td>{{ it.brand }}</td><td>{{ it.qty }}</td><td class="workspace-location">{{ it.location }}</td>
                </tr>
                <tr v-if="!d.low.length"><td colspan="5"><div class="workspace-empty">库存都很充足</div></td></tr>
              </tbody>
            </table>
          </div>
          <button class="workspace-panel-link" type="button" @click="go('browse', { sub: '' })">打开完整库存 <span>→</span></button>
        </section>
        <aside class="workspace-panel workspace-activity-panel">
          <div class="workspace-panel-head"><div><h2>最近活动</h2><p>来自出入账本</p></div></div>
          <div class="workspace-activity-list">
            <div v-for="r in d.recent" :key="r.id" class="workspace-activity" :class="{ 'is-in': r.total_delta > 0, 'is-out': r.total_delta < 0 }">
              <i></i><b>{{ r.action }} {{ signed(r.total_delta) }}<template v-if="r.status !== '正常'"> · {{ r.status }}</template></b>
              <span>{{ time(r.time) }} · {{ r.reason || r.details.length + " 项" }}</span>
            </div>
            <div v-if="!d.recent.length" class="workspace-empty">暂无操作记录</div>
          </div>
          <button class="workspace-panel-link" type="button" @click="go('ledger')">查看出入账本 <span>→</span></button>
        </aside>
      </div>
    </template>
  </section>
</template>
