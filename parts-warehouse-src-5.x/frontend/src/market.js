import {state,go,toast} from "./state.js"
import {post,DESKTOP} from "./api.js"

export const native=(action,payload={},opt)=>post("/api/market/desktop",{...payload,action},opt)
export const money=n=>n==null?"—":"¥"+(Number(n)/100).toFixed(2)
export const shortMoney=n=>"¥"+(Number(n)/100).toFixed(2).replace(/\.00$/,"")
export function openMarket(tab="matches"){
  go("market",{marketTab:tab,marketJump:(state.marketJump||0)+1,marketNotice:null})
}
let last=0, pending=0,serial=0
export function resetMarket(){
  last=0
  serial++
  pending=0
  Object.assign(state,{marketCount:0,marketNotice:null,marketTab:"matches"})
}
export async function checkMarket(force=false){
  if(pending||(!force&&Date.now()-last<25*60*1000))return
  const id=++serial
  pending=id
  try{
    const d=await post("/api/market/read",{summary:true,refresh:"auto"},{quiet:true})
    if(id!==serial)return
    last=Date.now()
    state.marketCount=d.stale?0:d.relevant
    if(d.notice&&state.page!=="market"){
      state.marketNotice=d.notice
      if(d.notice.desktop&&DESKTOP&&(document.hidden||!document.hasFocus())){
        native("notify",{message:d.notice.message},{quiet:true}).catch(()=>{})
      }
    }
  }catch{}finally{if(pending===id)pending=0}
}
export async function center(){
 if(DESKTOP){try{await native("center")}catch{}}
 else window.open("https://www.szlcsc.com/huodong.html","_blank","noopener,noreferrer")
}
export async function startStudio(){
 try{
   await native("studio")
   toast("PartsStudio 已启动")
   return true
 }catch{return false}
}
