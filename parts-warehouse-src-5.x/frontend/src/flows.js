import { state, ask, go, toast, changed } from "./state.js";
import { DESKTOP, get, post } from "./api.js";
import { grantNames, needsAttention, pickupMessage, requestId } from "./shareTerms.js";
export { grantNames };
let writes = 0;
export async function social(action, payload = {}, opt) {
  const result=await post("/api/social/" + action, payload, opt);
  if(!["device","overview","cached","match_local","match","notify_pickups","my_stock","grant_preview","local_status","invite_list"].includes(action))writes++;
  return result;
}
export const clone = (d) => JSON.parse(JSON.stringify(d));
export const newId = requestId;
export const quantity = v => /^[1-9]\d{0,7}$/.test(String(v));
export const number = v => Number(v || 0).toLocaleString("zh-CN");
export const stamp = t => String(t || "").replace("T"," ").slice(0,16);
export const partText = it => [it.brand, it.package, it.spec].filter(Boolean).join(" · ");
// 编码统一由后端 item_code 识别。保留用户主动清空的值，不再从封装或型号中截取。
const codeFrom = it => String(it.code || "").normalize("NFKC").trim().toUpperCase();
export const localTime=t=>t?new Date(t*1000).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}):"";
let refresh = 0, expiry, running = 0, lastPickup = "", loading, warmed = -1;
export async function pollSocial(){
  if (!running && state.session && !state.user?.offline) await loadSocial(true).catch(()=>{});
}
export function expireSocial(){
  const until=state.inbox?.sharedUntil || state.inbox?.expires;
  if(until && until*1000<=Date.now()){
    state.inbox={...state.inbox,offers:[],friends:[],expires:0,saved:0,sharedUntil:0,sharedCount:0,sharedVersion:"",offline:"请刷新授权副本"};
    state.stockScope="both";
    state.sharedOffer=null;
    if(state.session)loadSocial(true).catch(()=>{});
  }
}
function useInbox(res,warming=false){
  clearTimeout(expiry);
  state.socialFailed="";
  state.inbox={...res,warming,at:res.offline?null:Date.now()};
  if(!res.sharedCount)state.stockScope="both";
  const until=res.sharedUntil || res.expires;
  if(until)expiry=setTimeout(expireSocial,Math.max(0,until*1000-Date.now()+30));
}
export function loadSocial(quiet=false,force=false) {
  if(!state.session)return Promise.resolve();
  const key=JSON.stringify([state.profileVersion,state.borrowItem,writes]);
  if(!force && loading?.key===key)return loading.job;
  const job=refreshSocial(quiet,force).finally(()=>{if(loading?.job===job)loading=null});
  loading={key,job};
  return job;
}
async function refreshSocial(quiet,force) {
  if (!state.session) return;
  const n=++refresh,pv=state.profileVersion;
  running++;
  try{
    if(!state.inbox && state.user?.remote && !state.user.offline && warmed!==pv){
      warmed=pv;
      const cache=await social("cached",{},{quiet:true}).catch(()=>null);
      if(n!==refresh || pv!==state.profileVersion)return;
      if(cache?.expires && cache.offers.length)useInbox(cache,true);
    }
    const res=await social("overview",{need:state.borrowItem,force},{quiet});
    if(pv===state.profileVersion&&res.stockChanged)changed();
    if(n===refresh && pv===state.profileVersion){
      useInbox(res);
      const unread=res.loans.filter(l=>l.unread);
      if(unread.length&&unread[0].id!==lastPickup){
        lastPickup=unread[0].id;
        toast(pickupMessage(unread));
        if(DESKTOP)social("notify_pickups",{},{quiet:true}).catch(()=>{});
      }
    }
    return res;
  }catch(e){
    if(n===refresh && pv===state.profileVersion){state.inbox=null;state.sharedOffer=null;state.stockScope="both";state.socialFailed=e.message||"服务暂不可用"}
    throw e;
  }finally{running--}
}
export function actionsCount() {
  const b=state.inbox, uid=state.user?.id;
  if (!b) return 0;
  return b.friends.filter(f=>f.state==="pending" && f.created_by!==uid).length +
    b.loans.filter(l=>needsAttention(l,uid)).length+b.pending.length+(b.syncIssues?.length||0);
}
export async function openBom(b, copies) {
  try {
    const {item,hold}=await get("/api/boms/get",{id:b.id});
    go("outbound",{bom:{...item,items:hold?.items||item.items, copies:hold?.copies||copies||item.copies||1,held:!!hold}});
  } catch {}
}
export function createBom() {
  go("outbound",{bom:{name:"",copies:1,items:[]}});
}
let cartLoad, saving, timer;
export async function loadCart(reload=false) {
  if (state.cartReady && !reload) return true;
  const pv=state.profileVersion;
  if(cartLoad?.pv===pv) return cartLoad.job;
  const job=(async()=>{
    try {
      const r=await get("/api/cart");
      if(pv!==state.profileVersion)return false;
      Object.assign(state,{cart:r.items,cartVersion:r.version,cartReady:true,cartConflict:false,cartDirty:false});
      return true;
    } catch {return false;}
    finally {if(cartLoad?.pv===pv) cartLoad=null;}
  })();
  cartLoad={pv,job};
  return job;
}
export function markCart() {
  if(!state.cartReady) return;
  state.cartDirty=true;
  clearTimeout(timer);
  const pv=state.profileVersion;
  timer=setTimeout(()=>{ if(pv===state.profileVersion) flushCart(); },400);
}
export async function flushCart() {
  clearTimeout(timer);
  const pv=state.profileVersion;
  if(saving?.pv===pv) return saving.job;
  if(!state.cartDirty) return true;
  if(state.cartConflict) return false;
  const job=(async()=>{
    state.cartBusy=true;
    try {
      while(state.cartDirty&&pv===state.profileVersion){
        const items=clone(state.cart);
        const {version}=await post("/api/cart",{items,version:state.cartVersion});
        if(pv!==state.profileVersion)return false;
        state.cartVersion=version;
        state.cartDirty=JSON.stringify(items)!==JSON.stringify(state.cart);
      }
      return pv===state.profileVersion;
    } catch (e) {
      if(pv===state.profileVersion&&e.message.includes("清单已更新")) state.cartConflict=true;
      return false;
    } finally {
      if(pv===state.profileVersion) state.cartBusy=false;
      if(saving?.pv===pv) saving=null;
    }
  })();
  saving={pv,job};
  return job;
}
export async function appendCart(rows, label="") {
  const pv=state.profileVersion;
  if(!rows.length||!await loadCart()||pv!==state.profileVersion) return;
  if(!await ask("将 "+rows.length+" 行加入采购清单？已有 "+state.cart.length+" 行会保留。同一型号、品牌、封装、规格和编码的数量会相加。",{okText:"加入采购"})) return;
  if(!await flushCart()||pv!==state.profileVersion) return;
  const key=r=>JSON.stringify([r.name,r.brand||"",r.package||"",r.spec||"",codeFrom(r)]);
  for(const r of rows) {
    const old=state.cart.find(x=>key(x)===key(r) && quantity(x.qty));
    if (old) old.qty=Number(old.qty)+Number(r.qty);
    else state.cart.push({name:r.name,brand:r.brand||"",package:r.package||"",spec:r.spec||"",qty:Number(r.qty),code:codeFrom(r)});
  }
  state.cartLabel=label;
  markCart();
  go("purchase");
  if(await flushCart()) toast("已保存到采购清单");
}
