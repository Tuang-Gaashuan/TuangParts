import { go, toast } from "../state.js"
import { get } from "../api.js"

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
