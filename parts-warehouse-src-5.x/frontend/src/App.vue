<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from "vue";
import { state, go, uiGet, uiSet, answer } from "./state.js";
import { get } from "./api.js";
import { applyLook } from "./theme.js";
import Home from "./pages/Home.vue";
import Browse from "./pages/Browse.vue";
import Search from "./pages/Search.vue";
import Intake from "./pages/Intake.vue";
import Outbound from "./pages/Outbound.vue";
import BomLists from "./pages/BomLists.vue";
import LowStock from "./pages/LowStock.vue";
import Brands from "./pages/Brands.vue";
import Purchase from "./pages/Purchase.vue";
import Ledger from "./pages/Ledger.vue";
import RecentOps from "./components/RecentOps.vue";
import Settings from "./components/Settings.vue";
import Modal from "./components/Modal.vue";

const PAGES = { home: Home, browse: Browse, search: Search, intake: Intake, outbound: Outbound, boms: BomLists,
  lowstock: LowStock, brands: Brands, purchase: Purchase, ledger: Ledger };
const NAV = [
  ["home", "总览", "gauge"], ["browse", "库存", "grid"], ["intake", "入库", "box-in"], ["outbound", "出库", "box-out"],
  ["boms", "BOM 清单", "list"], ["lowstock", "低库存", "alert"], ["brands", "品牌库", "tag"],
  ["purchase", "淘宝采购", "cart"], ["ledger", "出入账本", "receipt"],
];

const collapsed = ref(uiGet("sidebar_collapsed") === "1");
const width = ref(Number(uiGet("sidebar_width")) || 0);
const q = ref("");

function applyShell() {
  document.body.classList.toggle("ws-sidebar-collapsed", collapsed.value);
  if (width.value) document.body.style.setProperty("--ws-sidebar-width", width.value + "px");
}
function toggleSidebar() {
  if (window.innerWidth <= 900) return document.body.classList.toggle("ws-sidebar-open");
  collapsed.value = !collapsed.value;
  uiSet("sidebar_collapsed", collapsed.value ? "1" : "0");
  applyShell();
}
function startResize(e) {
  const move = (ev) => {
    width.value = Math.max(190, Math.min(380, ev.clientX));
    applyShell();
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    uiSet("sidebar_width", String(width.value));
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up, { once: true });
  e.preventDefault();
}
function nav(page) {
  document.body.classList.remove("ws-sidebar-open");
  go(page, page === "browse" ? { sub: "" } : {});
}
function search() {
  go("search", { q: q.value.trim() });
}
function onKey(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    document.getElementById("sidebarSearchInput")?.focus();
  }
}

async function loadSettings() {
  try {
    state.settings = (await get("/api/settings", null, { quiet: true })).settings;
    applyLook(state.settings);
  } catch { /* 后端起不来时保持默认外观 */ }
}
async function loadLow() {
  try { state.lowCount = (await get("/api/lowstock", null, { quiet: true })).items.length; } catch { /* 忽略 */ }
}
watch(() => state.dataVersion, loadLow);

onMounted(() => {
  applyShell();
  loadSettings();
  loadLow();
  window.addEventListener("keydown", onKey);
});
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <button class="ws-menu-btn" type="button" @click="toggleSidebar" aria-label="打开导航"><svg class="ic"><use href="#i-menu" /></svg></button>
  <div class="ws-scrim" @click="toggleSidebar"></div>

  <aside class="workspace-sidebar" aria-label="工作区导航">
    <div class="sidebar-head">
      <div class="sidebar-brand" role="button" tabindex="0" @click="nav('home')">
        <span class="sidebar-brand-mark">TP</span>
        <span class="sidebar-brand-copy"><strong>TuangParts</strong><small>LOCAL WORKSPACE</small></span>
      </div>
      <button class="sidebar-collapse" type="button" @click="toggleSidebar" title="收起/展开侧边栏" aria-label="收起/展开侧边栏">
        <svg class="ic ic-sm" aria-hidden="true"><use href="#i-chevron-right" /></svg>
      </button>
    </div>
    <form class="sidebar-search" role="search" @submit.prevent="search">
      <svg class="ic" aria-hidden="true"><use href="#i-search" /></svg>
      <input id="sidebarSearchInput" v-model="q" class="sidebar-search-field" type="search" placeholder="搜索工作区" autocomplete="off" aria-label="搜索元件">
      <kbd>Ctrl K</kbd>
    </form>
    <div class="sidebar-group-label">工作区</div>
    <nav class="sidebar-nav">
      <button v-for="[id, label, icon] in NAV" :key="id" class="sidebar-nav-item" :class="{ active: state.page === id }"
              :data-label="label" type="button" @click="nav(id)">
        <svg class="ic nav-glyph" aria-hidden="true"><use :href="'#i-' + icon" /></svg><span>{{ label }}</span>
        <span v-if="id === 'lowstock' && state.lowCount" class="nav-badge">{{ state.lowCount }}</span>
      </button>
    </nav>
    <div class="sidebar-group-label sidebar-system-label">系统</div>
    <nav class="sidebar-nav">
      <button class="sidebar-nav-item" data-label="最近操作" type="button" @click="state.recentOpen = true">
        <svg class="ic nav-glyph" aria-hidden="true"><use href="#i-undo" /></svg><span>最近操作</span>
      </button>
      <button class="sidebar-nav-item" data-label="设置" type="button" @click="state.settingsOpen = true">
        <svg class="ic nav-glyph" aria-hidden="true"><use href="#i-sliders" /></svg><span>设置</span>
      </button>
    </nav>
    <div class="sidebar-status"><span class="status-dot"></span><span class="sidebar-status-copy">本地数据已就绪</span></div>
    <div class="sidebar-resize" title="拖动调整侧边栏宽度" @pointerdown="startResize"></div>
  </aside>

  <main>
    <KeepAlive :exclude="['Search']">
      <component :is="PAGES[state.page] || Home" :key="state.page" />
    </KeepAlive>
  </main>

  <RecentOps v-if="state.recentOpen" @close="state.recentOpen = false" />
  <Settings v-if="state.settingsOpen" @close="state.settingsOpen = false" @saved="loadSettings" />
  <Modal v-if="state.confirm" @close="answer(false)">
    <h3>请确认</h3>
    <p class="hint confirm-text">{{ state.confirm.text }}</p>
    <div class="modal-actions">
      <button class="btn btn-ghost" type="button" @click="answer(false)">取消</button>
      <button class="btn" :class="state.confirm.danger ? 'btn-danger' : 'btn-blue'" type="button" @click="answer(true)">{{ state.confirm.okText }}</button>
    </div>
  </Modal>
  <div class="toast" :class="{ show: state.toast, 'toast-error': state.toast?.kind === 'error' }" role="status" aria-live="polite">{{ state.toast?.text }}</div>
</template>
