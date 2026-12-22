// 全局小状态：当前页面、toast、界面偏好（桌面存 data/ui_state.json，浏览器存 localStorage）、数据变更通知。
import { reactive } from "vue";

export const state = reactive({
  marketCount:0,marketNotice:null,marketJump:0,marketTab:"matches",
  device: null, resuming:false, authOpen: false, authReturn: '', inbox: null, friendsTab: 'find', friendSource:"", profileBusy: false, cartReady: false, cartDirty: false, cartBusy: false, cartConflict:false, cartLabel:'',
  session: "", user: null, authJoin: false, socialFailed:"", profileVersion: 0, cartVersion: 0,
  sharedOffer: null, stockScope: "both",
  friendsQuery: "", shareItem:null, borrowItem:null, borrowBinding:null, bom:null, receipt:null, targetKey:null,
  page: "home", intakeTab:"",
  group: "", groupRoute:0, sub: "",            // 浏览页当前打开的子分类
  toast: null,        // {text, kind}
  recentOpen: false,
  settingsTab:"path",settingsOpen: false,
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

export function setProfile(account = {}, dest = "home") {
  if (state.confirm) answer(false);
  clearTimeout(timer);
  Object.assign(state, {session:account.session||"", user:account.user||null, page:dest,
    profileVersion:state.profileVersion+1, authOpen:false, authJoin:false, socialFailed:"", authReturn:"", inbox:null, settings:null,
    sharedOffer:null, stockScope:"both", intakeTab:"",
    friendsQuery:"", friendsTab:"find", friendSource:"", shareItem:null, borrowItem:null, borrowBinding:null, bom:null, receipt:null, targetKey:null, sub:"",
    toast:null, recentOpen:false, settingsOpen:false, group:"",groupRoute:0,q:"", cart:[], cartVersion:0, cartReady:false,
    cartBusy:false, cartDirty:false, cartConflict:false, cartLabel:"", lowCount:0});
  changed();
}
export function needLogin(dest = "friends", join = false) {
  if(state.resuming)return toast("正在连接共享站，请稍候");
  state.authJoin = !!join && !state.user?.remote;
  state.authOpen = true;
  state.authReturn = dest;
}
export function findFriend(item, qty = 1, binding=null) {
  if (!state.user) {
    // Guest drafts are never carried into another profile.
    needLogin();
    return;
  }
  go("friends", {friendSource:state.page,friendsTab:"find", friendsQuery:item.name || item.code || "",
    borrowBinding:binding,borrowItem:{name:item.name,brand:item.brand,package:item.package,spec:item.spec,code:item.code,qty}});
}
export function inventory(group=""){
  go("browse",{sub:"",group,groupRoute:state.groupRoute+1,targetKey:null});
}
export function locate(item) {
  if (item.friend) return openShared(item);
  go("browse", {sub:item.sub, targetKey:JSON.stringify(item.key)});
}
export function openShared(item, qty=1, binding=null) {
  if (!state.session || !item.friend) return;
  state.sharedOffer={...item,initial:qty,binding};
}
