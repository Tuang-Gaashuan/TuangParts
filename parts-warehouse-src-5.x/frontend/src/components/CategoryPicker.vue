<script setup>
import {computed,nextTick,ref,watch,onBeforeUnmount} from "vue"
import {get,post} from "../api.js"
import {state,uiGet,uiSet} from "../state.js"
import Modal from "./Modal.vue"
const props=defineProps({withUncat:Boolean,placeholder:{type:String,default:"选择子分类…"},item:Object})
const model=defineModel({type:String,default:""})
const open=ref(false),options=ref([]),q=ref(""),group=ref(""),index=ref(0),search=ref(),list=ref(),busy=ref(false)
const hints=ref([]),remote=ref([]),last=ref([]),limit=ref(50)
function expand(){const el=list.value;if(el&&el.scrollTop+el.clientHeight>el.scrollHeight-240)limit.value+=50}
const clean=v=>String(v||"").normalize("NFKC").toLowerCase().replace(/[\s/，、()（）_.-]/g,"")
const groups=computed(()=>[...new Set(options.value.map(x=>x.group))])
const memory=()=>"recent_categories_"+(state.user?.primary||!state.user?"main":state.user.id)
let timer,seq=0,session=0
const failure=ref("")
const sorted=computed(()=>{
 const query=clean(q.value)
 const key=clean(model.value)
 const terms=q.value.trim().split(/\s+/).map(clean).filter(Boolean)
 const hits=(query?remote.value:hints.value)
 const matches=[]
 for(const item of options.value){
  if(group.value&&group.value!==item.group)continue
  const hint=hits.find(x=>x.sub===item.sub)
  const name=clean(item.sub),family=clean(item.group)
  const aliases=item.aliases.map(clean)
  const tokens=[name,family,...aliases]
  const recent=last.value.indexOf(item.sub)
  let why=hint?.reason||(!query&&(name===key?"当前分类":recent>=0?"最近使用":item.count?"已有库存":""))
  let score=hint?500:0
  if(query){
    if(name===query)score+=450
    else if(aliases.includes(query)){score+=400;why=why||"别名匹配"}
    else if(name.startsWith(query))score+=300
    else if(name.includes(query))score+=250
    else if(aliases.some(t=>t.includes(query))){score+=200;why=why||"别名匹配"}
    else if(family.includes(query))score+=120
    else if(terms.every(t=>tokens.some(s=>s.includes(t))))score+=90
    else if(!hint)continue
  }else if(name===key)score+=260
  if(recent>=0)score+=42-recent
  if(item.count)score+=Math.min(30,item.count)
  matches.push({...item,why,score})
 }
 return matches.sort((a,b)=>b.score-a.score)
})
async function show(){
 const id=++session
 options.value=[];failure.value=""
 open.value=true;busy.value=true;q.value="";group.value="";index.value=0;remote.value=[]
 try{last.value=JSON.parse(uiGet(memory(),"[]"));if(!Array.isArray(last.value))last.value=[]}catch{last.value=[]}
 hints.value=props.item?.suggestions||props.item?.options||[]
 await nextTick();await nextTick();search.value?.focus()
 try{
  const result=await get("/api/categories/picker",null,{quiet:true})
  if(id!==session||!open.value)return
  options.value=result.options
  const r=props.item
  if(r?.name){
   const packet={name:r.name,category:r.category,brand:r.brand,spec:r.spec,package:r.package,code:r.code}
   const reply=await post("/api/categories/suggest",packet,{quiet:true})
   if(id===session&&open.value)hints.value=reply.options
  }
 }catch(e){if(id===session&&!options.value.length)failure.value=e.message}
 finally{if(id===session)busy.value=false}
}
function choose(v){
 model.value=v
 if(v&&v!=="未分类")uiSet(memory(),JSON.stringify([v,...last.value.filter(x=>x!==v)].slice(0,8)))
 open.value=false
}
watch([q,group,open],()=>{
 index.value=0;limit.value=50;list.value?.scrollTo(0,0);clearTimeout(timer);remote.value=[]
 const k=++seq
 if(!open.value||!q.value.trim())return
 timer=setTimeout(async()=>{
  try{const d=await post("/api/categories/suggest",{name:q.value.trim()},{quiet:true});if(seq===k)remote.value=d.options}catch{}
 },130)
})
function move(n){
 index.value=Math.max(0,Math.min(sorted.value.length-1,index.value+n))
 if(index.value>=limit.value-1)limit.value+=50
 nextTick(()=>list.value?.children[index.value]?.scrollIntoView({block:"nearest"}))
}
function submit(ev){
 if(!ev.isComposing&&sorted.value[index.value])choose(sorted.value[index.value].sub)
}
onBeforeUnmount(()=>clearTimeout(timer))
</script>
<template>
<button class="smart-pick" type="button" :class="{missing:!model||model==='未分类'}" aria-haspopup="dialog" :title="model||placeholder" @click="show">
 <span>{{model&&model!=="未分类"?model:model==="未分类"?"未分类 · 点击匹配":placeholder}}</span><svg class="ic"><use href="#i-chevron-down"/></svg>
</button>
<Teleport to="body">
 <Modal v-if="open" @close="open=false">
  <div class="chooser-head"><h3>选择分类</h3><button class="iconbtn" type="button" aria-label="关闭分类选择" @click="open=false"><svg class="ic"><use href="#i-x"/></svg></button></div>
  <p class="hint" v-if="item?.name" :title="[item.name,item.package||item.brand].filter(Boolean).join(' · ')">{{item.name}} · {{item.package||item.brand||"本机建议"}}</p>
  <div class="chooser-tools">
   <input ref="search" v-model="q" type="search" role="combobox" aria-expanded="true" aria-controls="tp-cat-options" :aria-activedescendant="'tp-cat-'+index" aria-label="搜索分类或型号" placeholder="型号或分类" title="支持型号、俗称或分类，如 TXU0202、红轴" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" @keydown.enter.prevent="submit">
   <select v-model="group" aria-label="限定大类"><option value="">全部大类</option><option v-for="g in groups" :key="g">{{g}}</option></select>
  </div>
  <div class="chooser-caption"><span>{{q||group?'找到 '+sorted.length+' 个分类':'推荐和常用优先'}}</span><span>↑ ↓ 选择　回车确认</span></div>
  <div class="chooser-options" role="listbox" id="tp-cat-options" ref="list" @scroll="expand">
   <button v-for="(o,i) in sorted.slice(0,limit)" type="button" role="option" tabindex="-1" :id="'tp-cat-'+i" :key="o.sub" :aria-selected="i===index" @click="choose(o.sub)">
    <span><b>{{o.sub}}</b><small>{{o.group}}</small></span>
    <small v-if="o.why" :class="{positive:o.score>=500}">{{o.why}}</small>
    <svg v-if="o.sub===model" class="ic"><use href="#i-check"/></svg>
   </button>
   <div v-if="failure" role="alert" class="notice bad">{{failure}} <button type="button" class="link" @click="show">重试</button></div>
   <p class="hint" v-else-if="!sorted.length">{{busy?'正在获取分类…':'未找到匹配项，试试搜索宽泛些的分类，如“连接器”。'}}</p>
  </div>
  <div class="modal-actions"><button class="link" v-if="withUncat" type="button" @click="choose('未分类')">先留在未分类</button><span class="spacer"></span><button class="btn" type="button" @click="open=false">取消</button></div>
 </Modal>
</Teleport>
</template>
