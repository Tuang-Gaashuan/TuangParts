<script setup>
import {computed,ref,watch} from "vue";
import {social,partText,grantNames} from "../flows.js";
import Modal from "./Modal.vue";
const props=defineProps({person:Object,mine:Array,busy:Boolean,catalog:Object});
const emit=defineEmits(["close","save"]);
const level=ref(props.person.given.level);
const cache=ref(props.person.given.cache);
const pickup=ref(!!props.person.given.pickup);
const preview=ref(null),loading=ref(false),failed=ref(""),query=ref(""),show=ref(false),limit=ref(25);
const descriptions=[
 "保留好友和已有的共享记录，隐藏全部物料。",
 "能看我主动转入共享箱的物料和可申请数量。",
 "还能查已归类的在库物料，普通库存只显示有货。",
 "还能看扣除项目预留后的可用数量。"
];
const own=computed(()=>props.catalog?.local!==false);
const extra=computed(()=>level.value>=2 && own.value);
const expanding=computed(()=>level.value>=2 && level.value>props.person.given.level);
const changed=computed(()=>level.value!==props.person.given.level||cache.value!==props.person.given.cache||pickup.value!==!!props.person.given.pickup);
const box=computed(()=>props.mine.filter(x=>!x.direct&&x.available>0));
const inventory=computed(()=>{
  if(!level.value)return [];
  const rows=box.value.map(x=>({...x,label:"共享箱"}));
  if(extra.value)rows.push(...(preview.value?.items||[]).map(x=>({...x,label:"普通库存"})));
  return rows;
});
const filtered=computed(()=>inventory.value.filter(x=>[x.name,x.package,x.brand,x.spec].join(" ").toLowerCase().includes(query.value.trim().toLowerCase())));
let serial=0;
watch(level,async (v,previous)=>{
  const seq=++serial;
  preview.value=null;failed.value="";query.value="";limit.value=25;loading.value=false;
  if(!v)cache.value=false;
  if(!v||v===2||previous===1&&v===3)pickup.value=false;
  if(!extra.value)return;
  loading.value=true;
  try{
    const r=await social("grant_preview",{level:v},{quiet:true});
    if(seq===serial)preview.value=r;
  }catch(e){if(seq===serial)failed.value=e.message}
  finally{if(seq===serial)loading.value=false}
},{immediate:true});
function save(){
  emit("save",{id:props.person.id,level:level.value,cache:cache.value,pickup:pickup.value,rev:props.person.given.rev,preview:preview.value?.preview});
}
function setPickup(e){
  pickup.value=e.target.checked
  if(pickup.value&&level.value===2)level.value=3
}
</script>
<template>
 <Modal wide @close="!busy&&emit('close')">
  <div class="grant-body">
   <div class="row-title"><div><h3>设置好友权限</h3><small>仅调整我对 {{person.display}} @{{person.handle}} 开放的内容</small></div>
    <button class="iconbtn" aria-label="关闭" @click="emit('close')">×</button></div>
   <div class="grant-choices" role="group" aria-label="对方可见的范围">
    <label v-for="(name,i) in grantNames" :key="name" :class="{picked:level===i}">
     <input type="radio" v-model="level" name="grant" :value="i" :aria-label="name">
     <span><b>{{name}}</b><small>{{descriptions[i]}}</small></span>
    </label>
   </div>
   <div v-if="level" class="grant-preview">
     <div v-if="!own&&level>=2" class="notice">普通库存由另一台设备提供。需要扩大权限时，请使用原仓库。</div>
     <p v-if="loading">正在读取我的库存…</p>
     <p v-else-if="failed" class="bad">{{failed}}</p>
     <div v-else class="row-title">
      <b>可见 {{box.length}} 批共享箱物料{{extra?' · '+(preview?.items.length||0)+' 种普通库存':''}}</b>
      <button v-if="inventory.length" class="link" @click="show=!show">{{show?'收起预览':'预览可见内容'}}</button>
     </div>
     <small v-if="preview?.skipped" class="warn">{{preview.skipped}} 行名称缺失或字段过长，已跳过。</small>
     <div v-if="show&&inventory.length" class="grant-list">
      <input type="search" v-model="query" placeholder="搜索将要开放的物料">
      <div v-for="o in filtered.slice(0,limit)" :key="o.id" class="line">
       <span class="spacer"><b>{{o.name}}</b><small>{{partText(o)}}</small></span><small>{{level===3&&pickup&&o.sub?o.sub:o.label}}</small>
       <b class="good">{{o.available===undefined?'有货':o.available+' 件'}}</b>
      </div>
      <small v-if="!filtered.length">没有匹配的物料</small>
      <button v-if="filtered.length>limit" class="link" @click="limit+=50">显示更多</button>
     </div>
     <p class="hint" v-if="level>=2">新增的已归类库存会自动更新。库位、备注、采购价和项目留在本机。</p>
     <p v-else class="hint">只有主动转入共享箱的物料对这位好友可见。</p>
   </div>
   <div v-if="level" class="grant-switches">
    <div class="offline-choice" :class="{enabled:pickup}">
      <label class="inline"><input type="checkbox" aria-label="允许直接领用" :checked="pickup" @change="setPickup"><b>允许直接领用</b></label>
      <small v-if="level===2">开启会切到「可看数量」，允许直接领用普通库存和共享箱物料。</small>
      <small v-else-if="level===3&&!pickup&&person.given.level===1&&person.given.pickup">已暂时取消免审批。若也允许领用普通库存，请重新勾选。</small>
      <small v-else-if="level===3 && pickup">普通库存将按分类显示在好友的库存页。对方确认领用后扣减可用数并通知你，你的电脑可离线。</small>
      <small v-else>{{level===3?'普通库存和共享箱':'仅共享箱'}}免审批。对方确认领用后扣减可用数并通知你。</small>
    </div>
    <div class="offline-choice" :class="{enabled:cache}">
    <label class="inline"><input type="checkbox" v-model="cache"><b>允许离线查看 24 小时</b></label>
    <small>好友断网后可查最近清单，仅供查看。撤销后，副本在重新联网刷新或到期时失效。</small>
    </div>
   </div>
   <p v-if="level<person.given.level&&level<2" class="notice">收回权限会取消该范围内尚未同意的申请，已同意的申请和交接记录仍然保留。</p>
   <div class="modal-actions">
    <button class="btn" @click="emit('close')">取消</button>
    <button class="btn btn-blue" :disabled="busy||!changed||expanding&&(!own||!preview||loading)" @click="save">保存权限</button>
   </div>
  </div>
 </Modal>
</template>
<style scoped>
.grant-body{display:flex;flex-direction:column;gap:16px;max-width:100%;overflow-wrap:anywhere}
.grant-body .row-title small,.grant-choices small,.offline-choice small{display:block;margin-top:4px}
.grant-choices{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.grant-choices label{display:flex;align-items:flex-start;gap:10px;border:var(--bd);border-radius:10px;padding:14px 16px;cursor:pointer}
.grant-choices label:hover{border-color:var(--accent)}
.grant-choices label.picked{border-color:var(--accent);background:var(--accent-soft)}
.grant-choices label.picked b{color:var(--accent)}
.grant-body input[type=radio],.grant-body input[type=checkbox]{width:16px;height:16px;min-width:16px;flex:none;accent-color:var(--accent);margin:2px 0 0}
.grant-preview{border-top:var(--separator);padding-top:15px}
.grant-preview .hint{font-size:var(--fs-sm);margin:7px 0 0}
.grant-list{overflow-y:auto;max-height:25vh;margin-top:12px}
.grant-list .line{padding:9px 4px;gap:12px}
.grant-list .spacer{flex:1 1 100px}
.grant-list input{width:100%;margin-bottom:5px}
.offline-choice{border:var(--bd);border-radius:9px;padding:13px 16px}
.grant-switches{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.offline-choice.enabled{border-color:var(--accent);background:var(--accent-soft)}
.offline-choice label{cursor:pointer}
.offline-choice small{padding-left:26px}
.grant-body .notice,.grant-body .modal-actions{margin:0}
@media(max-width:660px){.grant-choices,.grant-switches{grid-template-columns:1fr}.grant-choices label{padding:10px}.grant-body{gap:12px}.grant-body .row-title{align-items:flex-start}.offline-choice{padding:10px}}
</style>
