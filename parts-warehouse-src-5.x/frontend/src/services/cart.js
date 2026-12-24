import { cartState, workspace, toast, ask, go } from "../state.js"
import { get, post } from "../api.js"
import { clone } from "../format.js"
import { previewCart } from "../cartSources.js"

let cartLoad, saving, timer;
export async function loadCart(reload=false) {
  if (cartState.cartReady && !reload) return true;
  const pv=workspace.profileVersion;
  if(cartLoad?.pv===pv) return cartLoad.job;
  const job=(async()=>{
    try {
      const r=await get("/api/cart");
      if(pv!==workspace.profileVersion)return false;
      Object.assign(cartState,{cart:r.items,cartVersion:r.version,cartReady:true,cartConflict:false,cartDirty:false});
      return true;
    } catch {return false;}
    finally {if(cartLoad?.pv===pv) cartLoad=null;}
  })();
  cartLoad={pv,job};
  return job;
}
export function markCart() {
  if(!cartState.cartReady) return;
  cartState.cartDirty=true;
  clearTimeout(timer);
  const pv=workspace.profileVersion;
  timer=setTimeout(()=>{ if(pv===workspace.profileVersion) flushCart(); },400);
}
export async function flushCart() {
  clearTimeout(timer);
  const pv=workspace.profileVersion;
  if(saving?.pv===pv) return saving.job;
  if(!cartState.cartDirty) return true;
  if(cartState.cartConflict) return false;
  const job=(async()=>{
    cartState.cartBusy=true;
    try {
      while(cartState.cartDirty&&pv===workspace.profileVersion){
        const items=clone(cartState.cart);
        const {version}=await post("/api/cart",{items,version:cartState.cartVersion});
        if(pv!==workspace.profileVersion)return false;
        cartState.cartVersion=version;
        cartState.cartDirty=JSON.stringify(items)!==JSON.stringify(cartState.cart);
      }
      return pv===workspace.profileVersion;
    } catch (e) {
      if(pv===workspace.profileVersion&&e.message.includes("清单已更新")) cartState.cartConflict=true;
      return false;
    } finally {
      if(pv===workspace.profileVersion) cartState.cartBusy=false;
      if(saving?.pv===pv) saving=null;
    }
  })();
  saving={pv,job};
  return job;
}
export async function appendCart(rows, label="", caution="") {
  const pv=workspace.profileVersion;
  if(!rows.length||!await loadCart()||!await flushCart()||pv!==workspace.profileVersion) return;
  const snapshot=JSON.stringify(cartState.cart);
  let next;
  try {next=previewCart(cartState.cart,rows,label)}
  catch(e){return toast(e.message,"error")}
  const {added,removed,updated,replaced}=next;
  const text=caution+"将 "+rows.length+" 行加入采购清单？本次新增 "+added+" 件，减少 "+removed+" 件。"+
    (updated?"\n已有 "+updated+" 行来自同一需求，按本次缺口更新。":"")+
    (replaced?"\n其中 "+replaced+" 行物料已变化，将移除原需求并重新匹配。":"")+
    "\n其他来源和手工数量保留。";
  if(!await ask(text,{okText:"加入采购"})||pv!==workspace.profileVersion)return;
  if(snapshot!==JSON.stringify(cartState.cart))return toast("清单已变更，请重新核对","error");
  cartState.cart=next.items;
  if(snapshot!==JSON.stringify(next.items))markCart();
  go("purchase",{cartLabel:label||"临时需求"});
  if(await flushCart()) toast("已保存到采购清单");
}
export async function applyTopupToCart(changes, { note = "" } = {}) {
  const pv = workspace.profileVersion;
  if (!Array.isArray(changes) || !changes.length) return false;
  if (!await loadCart() || !await flushCart() || pv !== workspace.profileVersion) return false;
  const snapshot = JSON.stringify(cartState.cart);
  const totals = new Map(), firstIndex = new Map();
  cartState.cart.forEach((row, index) => {
    const code = String(row.code || "").trim().toUpperCase();
    if (!code) return;
    totals.set(code, (totals.get(code) || 0) + (Number(row.qty) || 0));
    if (!firstIndex.has(code)) firstIndex.set(code, index);
  });
  const updates = [], seen = new Set();
  for (const item of changes) {
    const code = String(item?.code || "").trim().toUpperCase();
    if (!code || seen.has(code) || !firstIndex.has(code)) continue;
    const before = totals.get(code) || 0;
    const hasActual = item.actual !== undefined && item.actual !== null && item.actual !== "" && Number.isFinite(Number(item.actual));
    const delta = hasActual
      ? Math.max(0, Math.round(Number(item.actual)) - before)
      : Math.max(0, Math.round(Number(item.extraQty) || 0));
    if (delta <= 0) continue;
    seen.add(code);
    updates.push({ code, index: firstIndex.get(code), before, after: before + delta, delta });
  }
  if (!updates.length) {
    toast("当前清单已满足该凑单数量，无需调整");
    return false;
  }
  const lines = updates.map(u => `${u.code}：${u.before} → ${u.after}（+${u.delta}）`);
  const text = "将按凑单方案调整采购清单数量：\n" + lines.join("\n") +
    (note ? "\n\n" + note : "") + "\n\n增量记为手工凑单量，原有需求来源保留不变。";
  if (!await ask(text, { okText: "应用补量" }) || pv !== workspace.profileVersion) return false;
  if (snapshot !== JSON.stringify(cartState.cart) || cartState.cartConflict) {
    toast("清单已变更，请重新核对", "error");
    return false;
  }
  for (const u of updates) {
    cartState.cart[u.index].qty = (Number(cartState.cart[u.index].qty) || 0) + u.delta;
  }
  markCart();
  const saved = await flushCart();
  if (!saved) {
    toast("补量已写入本页，但保存失败，请检查冲突", "error");
    return false;
  }
  toast("已按凑单方案更新采购清单");
  return true;
}

export async function applyWorkflowPlanToCart(substitutions = [], qtyUpdates = [], {
  note = "", codeChoices = [], expectedVersion,
} = {}) {
  const pv = workspace.profileVersion;
  if (!await loadCart() || !await flushCart() || pv !== workspace.profileVersion) return false;
  const changed = () => expectedVersion !== undefined && expectedVersion !== cartState.cartVersion;
  if (changed() || cartState.cartConflict || (codeChoices.length && expectedVersion === undefined)) {
    toast("清单版本已变化，请重新配单", "error");
    return false;
  }
  const snapshot = JSON.stringify(cartState.cart);
  const subMap = new Map();
  for (const s of substitutions || []) {
    const fromCode = String(s?.fromCode || "").trim().toUpperCase();
    const toCode = String(s?.toCode || "").trim().toUpperCase();
    if (fromCode && toCode) subMap.set(fromCode, { ...s, fromCode, toCode });
  }
  const qtyMap = new Map();
  for (const u of qtyUpdates || []) {
    const code = String(u?.code || "").trim().toUpperCase();
    const actual = Math.round(Number(u?.actual) || 0);
    if (code && actual > 0) qtyMap.set(code, actual);
  }

  const next = clone(cartState.cart);
  const summaryLines = [];

  if (codeChoices.length) {
    // 与 workspace.cart_rows 一致，预览中的行号不计入新建时的空白占位行。
    const rows = next.filter(row => row.sources?.length || ![undefined,null,"",1,"1"].includes(row.qty) ||
      [row.name,row.brand,row.package,row.spec,row.code,row.confirmedModel].some(v => String(v || "").trim()));
    const validCode = /^C[0-9]{3,12}$/;
    for (const {line,model,code} of codeChoices) {
      const row = rows[line - 1];
      if (!Number.isInteger(line) || !row || !model || String(row.name || row.mpn || "").trim() !== model ||
          validCode.test(String(row.code || "").trim().toUpperCase()) || !validCode.test(code)) {
        toast("补码行与当前清单不符，请重新配单", "error");
        return false;
      }
      summaryLines.push(`第 ${line} 行 ${model} 补码 ${code}`);
      row.code = code;
      row.confirmedModel = model;
    }
  }

  for (const row of next) {
    const origCode = String(row.code || "").trim().toUpperCase();
    const sub = subMap.get(origCode);
    if (sub && !sub.resolvesAlert) {
      summaryLines.push(`替换 ${origCode} → ${sub.toCode}（${sub.toBrand || sub.toModel || ""}）`);
      row.code = sub.toCode;
      row.confirmedModel = sub.toModel || "";
      if (sub.toBrand) row.brand = sub.toBrand;
      if (sub.toModel && !row.name) row.name = sub.toModel;
    } else if (sub && sub.resolvesAlert) {
      summaryLines.push(`解卡 ${origCode} → ${sub.toCode}（${sub.toBrand || sub.toModel || ""}）`);
      row.code = sub.toCode;
      row.confirmedModel = sub.toModel || "";
      if (sub.toBrand) row.brand = sub.toBrand;
    }
  }

  // 合并同一目标编码后的首次索引和当前需求总量
  const totals = new Map(), firstIdx = new Map();
  next.forEach((row, idx) => {
    const code = String(row.code || "").trim().toUpperCase();
    if (!code) return;
    totals.set(code, (totals.get(code) || 0) + (Number(row.qty) || 0));
    if (!firstIdx.has(code)) firstIdx.set(code, idx);
  });

  for (const [code, actual] of qtyMap.entries()) {
    if (!firstIdx.has(code)) continue;
    const before = totals.get(code) || 0;
    const delta = actual - before;
    if (delta > 0) {
      next[firstIdx.get(code)].qty = (Number(next[firstIdx.get(code)].qty) || 0) + delta;
      summaryLines.push(`加量 ${code}：${before} → ${actual}（+${delta}）`);
    }
  }

  if (!summaryLines.length) {
    toast("当前采购清单已与该方案一致，无需修改");
    return false;
  }
  const preview = summaryLines.slice(0, 10).join("\n") +
    (summaryLines.length > 10 ? `\n… 另有 ${summaryLines.length - 10} 项调整` : "");
  const text = `确认将寻优方案写入采购清单（共 ${summaryLines.length} 项）？\n${preview}` +
    (note ? `\n\n${note}` : "");
  if (!await ask(text, { okText: "应用到清单" }) || pv !== workspace.profileVersion) return false;
  if (changed() || snapshot !== JSON.stringify(cartState.cart) || cartState.cartConflict) {
    toast("清单已变更，请重新核对", "error");
    return false;
  }
  cartState.cart = next;
  markCart();
  const saved = await flushCart();
  if (!saved) {
    toast("方案已写入本页，但保存失败，请检查冲突", "error");
    return false;
  }
  toast("已将寻优方案应用到采购清单");
  return true;
}
