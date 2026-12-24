import { ui } from "./stores.js"

let timer = 0;
export function toast(text, kind = "info") {
  ui.toast = { text: String(text), kind };
  clearTimeout(timer);
  timer = setTimeout(() => (ui.toast = null), kind === "error" ? 5200 : 2600);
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
    if (ui.confirm) answer(false);
    ui.confirm = { text, okText, danger, resolve };
  });
}
export function answer(v) {
  ui.confirm?.resolve(v);
  ui.confirm = null;
}

export function clearFeedback() {
  if (ui.confirm) answer(false)
  clearTimeout(timer)
  ui.toast = null
}
