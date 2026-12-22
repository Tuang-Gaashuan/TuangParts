// 全局小状态：当前页面、toast、界面偏好（桌面存 data/ui_state.json，浏览器存 localStorage）、数据变更通知。
import { reactive } from "vue";

export const state = reactive({
  page: "home",
  sub: "",            // 浏览页当前打开的子分类
  toast: null,        // {text, kind}
  recentOpen: false,
  settingsOpen: false,
  dataVersion: 0,     // 任何写操作成功后 +1，页面据此刷新
  lowCount: 0,
  settings: null,     // GET /api/settings 的结果（AI 段只有 api_key_set）
  confirm: null,      // {text, okText, danger, resolve}
  q: "",              // 全局搜索词
  cart: [],           // 待采购：[{name, brand, package, spec, qty}]
});

let timer = 0;
export function toast(text, kind = "info") {
  state.toast = { text: String(text), kind };
  clearTimeout(timer);
  timer = setTimeout(() => (state.toast = null), kind === "error" ? 5200 : 2600);
}

export function changed() {
  state.dataVersion++;
}

export function go(page, extra = {}) {
  Object.assign(state, extra, { page });
}

const UI = window.__TP_UI__ || null;
export function uiGet(key, def = "") {
  if (UI) return key in UI ? UI[key] : def;
  try { return localStorage.getItem("tp." + key) ?? def; } catch { return def; }
}
export function uiSet(key, value) {
  if (UI) {
    UI[key] = value;
    window.pywebview?.api?.ui_set(key, value);
    return;
  }
  try { localStorage.setItem("tp." + key, value); } catch { /* 隐私模式 */ }
}

// 确认框：不用 window.confirm（WebView2 里会弹「此页面显示」原生框）
export function ask(text, { okText = "确定", danger = false } = {}) {
  return new Promise((resolve) => {
    state.confirm = { text, okText, danger, resolve };
  });
}
export function answer(v) {
  state.confirm?.resolve(v);
  state.confirm = null;
}
