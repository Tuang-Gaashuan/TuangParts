import { accountState, route, sharing, workspace, toast, changed } from "../state.js"
import { DESKTOP, post } from "../api.js"
import { grantNames, needsAttention, pickupMessage } from "../shareTerms.js"

export { grantNames };
let writes = 0;
export async function social(action, payload = {}, opt) {
  const result=await post("/api/social/" + action, payload, opt);
  if(!["device","overview","cached","match_local","match","notify_pickups","my_stock","grant_preview","local_status","invite_list"].includes(action))writes++;
  return result;
}
let refresh = 0, expiry, lastPickup = "", loading, warmed = -1
export function resetSocial() {
  clearTimeout(expiry)
  refresh++
  loading = null
  writes = 0
  lastPickup = ""
  warmed = -1
}
export async function pollSocial(){
  if (!loading && accountState.session && !accountState.user?.offline) await loadSocial(true).catch(()=>{});
}
export function expireSocial(){
  const until=sharing.inbox?.sharedUntil || sharing.inbox?.expires;
  if(until && until*1000<=Date.now()){
    sharing.inbox={...sharing.inbox,offers:[],friends:[],expires:0,saved:0,sharedUntil:0,sharedCount:0,sharedVersion:"",offline:"请刷新授权副本"};
    route.stockScope="both";
    sharing.sharedOffer=null;
    if(accountState.session)loadSocial(true).catch(()=>{});
  }
}
function useInbox(res,warming=false){
  clearTimeout(expiry);
  sharing.socialFailed="";
  sharing.inbox={...res,warming,at:res.offline?null:Date.now()};
  if(!res.sharedCount)route.stockScope="both";
  const until=res.sharedUntil || res.expires;
  if (until) {
    const profile = workspace.profileVersion
    expiry = setTimeout(() => {
      if (profile === workspace.profileVersion) expireSocial()
    }, Math.max(0, until * 1000 - Date.now() + 30))
  }
}
export function loadSocial(quiet=false,force=false) {
  if(!accountState.session)return Promise.resolve();
  const key=JSON.stringify([workspace.profileVersion,route.borrowItem,writes]);
  if(!force && loading?.key===key)return loading.job;
  const job=refreshSocial(quiet,force).finally(()=>{if(loading?.job===job)loading=null});
  loading={key,job};
  return job;
}
async function refreshSocial(quiet,force) {
  if (!accountState.session) return;
  const n=++refresh,pv=workspace.profileVersion;
  try{
    if(!sharing.inbox && accountState.user?.remote && !accountState.user.offline && warmed!==pv){
      warmed=pv;
      const cache=await social("cached",{},{quiet:true}).catch(()=>null);
      if(n!==refresh || pv!==workspace.profileVersion)return;
      if(cache?.expires && cache.offers.length)useInbox(cache,true);
    }
    const res=await social("overview",{need:route.borrowItem,force},{quiet});
    if (pv === workspace.profileVersion && res.stockChanged) changed()
    if(n===refresh && pv===workspace.profileVersion){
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
    if(n===refresh && pv===workspace.profileVersion){sharing.inbox=null;sharing.sharedOffer=null;route.stockScope="both";sharing.socialFailed=e.message||"服务暂不可用"}
    throw e;
  }
}
export function actionsCount() {
  const b=sharing.inbox, uid=accountState.user?.id;
  if (!b) return 0;
  return b.friends.filter(f=>f.state==="pending" && f.created_by!==uid).length +
    b.loans.filter(l=>needsAttention(l,uid)).length+b.pending.length+(b.syncIssues?.length||0);
}
