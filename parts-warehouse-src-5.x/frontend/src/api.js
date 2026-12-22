// 统一请求：桌面模式经 pywebview 桥在进程内调用路由表（不开端口），浏览器/--no-window 模式走 fetch。
// 返回后端 JSON；{ok:false} 时弹 toast 并抛错（调用方 catch 后通常什么都不用做）。
import { toast } from "./state.js";

export const DESKTOP = !!window.__TP_DESKTOP__;

function ready() {
  if (window.pywebview?.api) return Promise.resolve();
  return new Promise((res) => window.addEventListener("pywebviewready", res, { once: true }));
}

function b64(file) {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",")[1] || "");
    r.onerror = rej;
    r.readAsDataURL(file);
  });
}

export class ApiError extends Error {}

async function raw(method, path, body, files) {
  if (DESKTOP) {
    await ready();
    let form = null;
    if (files) {
      form = { fields: body || {}, files: [] };
      for (const [field, f] of Object.entries(files)) form.files.push({ field, name: f.name, b64: await b64(f) });
    }
    return window.pywebview.api.request(method, path, files ? null : body ?? null, form);
  }
  const init = { method };
  if (files) {
    const fd = new FormData();
    Object.entries(body || {}).forEach(([k, v]) => fd.append(k, v));
    Object.entries(files).forEach(([k, f]) => fd.append(k, f));
    init.body = fd;
  } else if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }
  const r = await fetch(path, init);
  if (!(r.headers.get("content-type") || "").includes("json")) return { ok: false, error: `HTTP ${r.status}` };
  return r.json();
}

export async function request(method, path, body, files, { quiet = false } = {}) {
  let res;
  try {
    res = await raw(method, path, body, files);
  } catch (e) {
    res = { ok: false, error: "请求失败：" + (e?.message || e) };
  }
  if (!res || res.ok === false) {
    const msg = res?.error || "操作失败";
    if (!quiet) toast(msg, "error");
    throw new ApiError(msg);
  }
  return res;
}

export const get = (path, params, opt) => {
  const q = params ? "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null)) : "";
  return request("GET", path + q, undefined, null, opt);
};
export const post = (path, body = {}, opt) => request("POST", path, body, null, opt);
export const upload = (path, files, fields = {}, opt) => request("POST", path, fields, files, opt);

// 背景图等数据目录文件的地址：桌面模式经桥转成 data: URL
export async function dataUrl(rel) {
  if (!rel) return "";
  if (!DESKTOP) return "/data/" + rel.split("/").map(encodeURIComponent).join("/");
  await ready();
  return window.pywebview.api.data_url(rel);
}

// 打开导出的文件：桌面用系统程序打开；浏览器模式只提示路径
export async function openPath(path) {
  if (!DESKTOP) return toast("已保存到：" + path);
  try { await post("/api/open", { path }); } catch { /* toast 已提示 */ }
}
