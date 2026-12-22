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
import {previewCart} from "./cartSources.js";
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
export async function openBom(b, copies, inspectSubstitute=false) {
  try {
    const inspect=inspectSubstitute?{batchId:b.batchId,index:b.rootIndex,name:b.name,code:b.code}:null;
    if(b.remaining){
      const {remaining}=await get("/api/boms");
      const task=remaining[b.remaining];
      if(!task)return toast("这笔补领已处理，请重新盘点","error");
      go("outbound",{bom:{...task,id:"",remaining:b.remaining,copies:1,inspect}});
      return;
    }
    const {item,hold}=await get("/api/boms/get",{id:b.id||b.projectId});
    go("outbound",{bom:{...item,items:hold?.items||item.items, copies:hold?.copies||copies||item.copies||1,held:!!hold,inspect}});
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
export async function appendCart(rows, label="", caution="") {
  const pv=state.profileVersion;
  if(!rows.length||!await loadCart()||!await flushCart()||pv!==state.profileVersion) return;
  const snapshot=JSON.stringify(state.cart);
  let next;
  try {next=previewCart(state.cart,rows,label)}
  catch(e){return toast(e.message,"error")}
  const {added,removed,updated,replaced}=next;
  const text=caution+"将 "+rows.length+" 行加入采购清单？本次新增 "+added+" 件，减少 "+removed+" 件。"+
    (updated?"\n已有 "+updated+" 行来自同一需求，按本次缺口更新。":"")+
    (replaced?"\n其中 "+replaced+" 行物料已变化，将移除原需求并重新匹配。":"")+
    "\n其他来源和手工数量保留。";
  if(!await ask(text,{okText:"加入采购"})||pv!==state.profileVersion)return;
  if(snapshot!==JSON.stringify(state.cart))return toast("清单已变更，请重新核对","error");
  state.cart=next.items;
  state.cartLabel=label||"临时需求";
  if(snapshot!==JSON.stringify(next.items))markCart();
  go("purchase");
  if(await flushCart()) toast("已保存到采购清单");
}
