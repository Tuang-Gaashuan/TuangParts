<script setup>
import { computed, reactive, ref, watch } from "vue";
import { get, post } from "../api.js";
import { state, ask, toast, changed } from "../state.js";
import LedgerList from "../components/LedgerList.vue";
import { useActiveLoad } from "../composables/useActiveLoad.js";

const defaults=()=>({start:"",end:"",action:"",undoable:false});
const f=reactive(defaults()), q=ref(""), records=ref([]), limit=ref(500);
const loading=ref(false), clearing=ref(false), failure=ref(""), more=ref(false);
const ACTIONS = ["入库","出库","调整","删除","移动","导入数据包","撤回","取消撤回"];
const filtered=computed(()=>!!(f.start||f.end||f.action||f.undoable||q.value.trim()));
const shown=computed(()=>{
  const words=q.value.trim().toLowerCase().split(/\s+/);
  if(!q.value.trim())return records.value;
  return records.value.filter(r=>{
    const text=[r.action,r.reason,r.source,r.id,r.time,...r.details.map(d=>[d.table,d.name,d.key,d.before,d.after].join(" "))].join(" ").toLowerCase();
    return words.every(w=>text.includes(w));
  });
});
watch(f,()=>{limit.value=500});
const load = useActiveLoad([
  () => state.dataVersion, () => f.start, () => f.end, () => f.action, () => f.undoable, limit,
], async (_, previous, current) => {
  failure.value="";
  if(f.start&&f.end&&f.start>f.end){
    failure.value="开始日期晚于结束日期，请调整日期。";
    loading.value=false;
    return;
  }
  loading.value=true;
  try {
    const result=await get("/api/ledger",{...f,undoable:f.undoable?1:0,limit:limit.value+1},{quiet:true});
    if(!current())return;
    more.value=result.records.length>limit.value;
    records.value=result.records.slice(0,limit.value);
  }catch(e){if(current())failure.value=e.message;return false}
  finally{if(current())loading.value=false}
});
function reset(){Object.assign(f,defaults());q.value=""}
async function clear(){
  if(clearing.value||!await ask("将清空全部账本，包括当前筛选范围外的记录。系统先备份到 data/backups。清空后无法再撤回之前的操作。",{okText:"清空全部账本",danger:true}))return;
  clearing.value=true;
  try{toast((await post("/api/ledger/clear")).message);changed()}
  catch{}finally{clearing.value=false}
}
</script>

<template>
  <section class="ledger-page" data-kicker="09 · 出入账本" :aria-busy="loading">
    <div class="detail-head"><h2><svg class="ic" aria-hidden="true"><use href="#i-receipt"/></svg> 出入账本</h2>
      <span class="count-badge" v-if="!failure">{{loading?"读取中…":shown.length+" 条"+(more?' · 已载入最近 '+records.length+' 条':'')}}</span>
      <span class="spacer"></span>
      <button class="link" v-if="records.length&&!filtered&&!failure" type="button" :disabled="clearing||loading" @click="clear">清空账本</button>
    </div>
    <form class="ledger-tools" @submit.prevent="load">
      <label>开始 <input v-model="f.start" type="date"></label>
      <label>结束 <input v-model="f.end" type="date"></label>
      <select v-model="f.action" aria-label="操作类型">
        <option value="">全部记录</option>
        <option v-for="a in ACTIONS" :key="a" :value="a">{{a}}</option>
      </select>
      <input v-model="q" type="search" aria-label="筛选已载入记录" placeholder="物料、项目、库位或来源">
      <label class="inline"><input type="checkbox" v-model="f.undoable">仅可撤回</label>
      <button v-if="filtered" class="link" type="button" @click="reset">重置</button>
      <button class="btn btn-sm" :disabled="loading" type="submit"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg> 查询</button>
    </form>
    <div v-if="failure" class="notice bad" role="alert">{{failure}} <button class="link" @click="load">重试</button></div>
    <p v-else-if="loading&&!records.length" role="status" class="hint">正在读取账本…</p>
    <template v-else>
      <p v-if="more" class="hint">关键词只筛选已载入的 {{records.length}} 条记录，可缩小日期范围或继续加载。</p>
      <LedgerList v-if="shown.length" :records="shown" :inert="loading"/>
      <div class="blank panel" v-else><b>{{filtered?'已载入的记录中没有匹配项':'暂无出入库记录'}}</b>
        <button class="link" v-if="filtered" @click="reset">清除筛选</button>
      </div>
      <button class="btn btn-sm" v-if="more" :disabled="loading" @click="limit+=500">加载更早的记录</button>
    </template>
  </section>
</template>
