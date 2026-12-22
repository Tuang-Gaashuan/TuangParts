<script setup>
import {ref,computed,watch,onBeforeUnmount} from 'vue'
import {partFilter} from '../partSearch.js'
const props=defineProps({api:Function,meta:Object,portal:Boolean,busy:Boolean})
defineEmits(["toggle"])
const snapshot=ref(null),search=ref(""),limit=ref(60),error=ref(""),loading=ref(false)
const rows=computed(()=> (snapshot.value?.items||[]).filter(partFilter(search.value)))
const enabled=computed(()=>!!props.meta?.private)
const stamp=computed(()=>props.meta?.stamp?new Date(props.meta.stamp*1000).toLocaleString("zh-CN",{hour12:false}):"")
let generation=0
async function load(){
 const seq=++generation
 error.value=""
 if(!props.meta){snapshot.value=null;loading.value=false;return}
 loading.value=true
 try{
   const result=await props.api('my_stock',{})
   if(seq===generation)snapshot.value=result
 } catch(e){if(seq===generation){snapshot.value=null;error.value=e.message}}
 finally{if(seq===generation)loading.value=false}
}
watch([()=>props.meta?.stamp,()=>props.meta?.revision||props.meta?.signature,()=>props.meta?.level,()=>props.meta?.private],load,{immediate:true})
watch(search,()=>limit.value=60)
onBeforeUnmount(()=>{generation++})
</script>
<template>
 <section class="cloud-stock">
  <div class="cloud-head">
   <div><h2>我的云库存</h2>
    <p>{{stamp?'服务器更新于 '+stamp:'尚未同步普通库存'}}</p>
   </div>
   <button v-if="!portal&&meta?.local!==false" type="button" :disabled="busy||loading" :class="enabled?'btn btn-sm':'btn btn-blue btn-sm'" @click="$emit('toggle',!enabled)">{{enabled?'关闭私有同步':'开启私有同步'}}</button>
  </div>
  <p class="cloud-info" v-if="enabled">已开启私有同步。这里仅本人可见，好友按各自权限查看。数量已扣除项目预留，同规格跨库位合并。</p>
  <p class="cloud-info" v-else-if="meta">这里显示按现有权限同步的清单。停止最后一份普通库存授权后，清单将移除。</p>
  <p class="cloud-info" v-else>{{portal?'在原电脑的「好友共享 → 我的云库存」开启私有同步。':'开启后可用手机登录查看本仓库的可用数。库位、采购价、备注和项目只在本机保存。'}}</p>
  <div v-if="error" role="alert">{{error}} <button type="button" @click="load">重试</button></div>
  <p v-else-if="loading&&!snapshot" role="status">正在读取云库存…</p>
  <template v-else-if="snapshot?.catalog">
    <div class="cloud-controls">
      <input v-model="search" type="search" placeholder="搜索云端型号、封装或规格" aria-label="搜索我的云库存">
      <span>{{rows.length}} 种<template v-if="snapshot.quantity!=null"> · {{rows.reduce((n,r)=>n+(r.available||0),0).toLocaleString('zh-CN')}} 件</template></span>
    </div>
    <div class="cloud-table">
      <div v-for="row in rows.slice(0,limit)" :key="row.id" class="cloud-row">
        <div><b>{{row.name}}</b><small>{{[row.brand,row.package,row.spec].filter(Boolean).join(' · ')}}</small></div>
        <strong>{{row.available==null?'有货':row.available+' 件'}}</strong>
      </div>
      <p v-if="!rows.length">{{search?'没有匹配的物料':'没有已归类且可用的物料'}}</p>
    </div>
    <button v-if="rows.length>limit" class="link" type="button" @click="limit+=100">显示更多</button>
  </template>
 </section>
</template>
<style scoped>
.cloud-stock{margin:15px 0;min-width:0}
.cloud-head,.cloud-controls,.cloud-row{display:flex;align-items:center;justify-content:space-between;gap:12px}
.cloud-head,.cloud-controls{flex-wrap:wrap}
.cloud-stock h2{font-size:19px;margin:0 0 4px}
.cloud-stock p,.cloud-row small{font-size:13px;color:var(--text-2,#506b64);line-height:1.65;margin:0}
.cloud-stock .cloud-info{margin:14px 0;padding:12px 15px;background:var(--surface-2,#e0eee7);border-radius:10px}
.cloud-controls input{min-width:0;flex:1 0 min(100%,210px);max-width:540px}
.cloud-controls span,.cloud-row strong{flex:none;font-variant-numeric:tabular-nums;font-size:14px;color:var(--accent,#096f5d)}
.cloud-table{margin-top:12px;padding:3px 16px;border:1px solid var(--border,#d9e1dc);border-radius:12px;background:var(--surface,#fff)}
.cloud-row{padding:12px 0}
.cloud-row+.cloud-row{border-top:1px solid color-mix(in srgb,currentColor 12%,transparent)}
.cloud-row div{min-width:0;overflow-wrap:anywhere}
.cloud-row small{display:block;margin-top:2px}
.cloud-table p{padding:20px 0;text-align:center}
</style>
