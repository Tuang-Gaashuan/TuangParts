<script setup>
import {ref,onMounted,computed} from "vue"
const props=defineProps({api:Function,origin:String})
const rows=ref([]),inv=ref(null),busy=ref(false),error=ref(""),copied=ref(false)
const stamp=t=>new Date(t*1000).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false})
const link=computed(()=>inv.value?props.origin+"/#invite="+encodeURIComponent(inv.value.invite):"")
async function run(type="invite_list",id=""){
 if(busy.value)return
 busy.value=true;error.value=""
 try{
  const res=await props.api(type,{id},{quiet:true})
  if(type==="invite_create"){inv.value=res;copied.value=false}
  if(type==="invite_revoke"&&id===inv.value?.id)inv.value=null
  rows.value=(type==="invite_list"?res:await props.api("invite_list",{},{quiet:true})).items
 }catch(e){error.value=e.message}finally{busy.value=false}
}
const display=ref()
async function copy(){
 try{await navigator.clipboard.writeText(link.value);copied.value=true}
 catch{display.value?.focus();display.value?.select();try{copied.value=document.execCommand("copy")}catch{};if(!copied.value)error.value="已选中链接，请复制后单独发给对方"}
}
onMounted(()=>run())
</script>
<template>
 <section class="tp-invites">
  <div class="invite-row"><b>单次注册邀请</b><button type="button" :disabled="busy" class="btn btn-blue primary" @click="run('invite_create')">生成邀请</button></div>
  <p>把完整链接发给一位朋友。对方可在浏览器打开，或在桌面端「连接好友服务」粘贴链接。注册后你点「通过」即可。链接单次有效，24 小时后过期，仅生成时可复制。</p>
  <div class="invite-row" v-if="inv"><input ref="display" readonly aria-label="单次邀请链接" :value="link" @click="$event.target.select()"><button type="button" class="btn" @click="copy">{{copied?'已复制':'复制链接'}}</button></div>
  <div class="invite-row" v-for="r of rows" :key="r.id"><small>{{r.id===inv?.id?'刚生成':'#'+r.id.slice(0,5)}} · {{stamp(r.expires)}} 到期</small><button type="button" class="link plain" :disabled="busy" @click="run('invite_revoke',r.id)">撤销邀请</button></div>
  <p class="bad error" v-if="error" role="alert">{{error}}</p>
 </section>
</template>
<style scoped>
.tp-invites{display:grid;gap:10px;padding:16px 0 4px;min-width:0}
.tp-invites p{font-size:.92em;line-height:1.7;margin:0;color:var(--muted,#526360)}
.tp-invites .error{color:var(--bad,#ad391e)}
.invite-row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.invite-row input{flex:1 1 140px;min-width:0}
.invite-row button{flex-shrink:0}
</style>
