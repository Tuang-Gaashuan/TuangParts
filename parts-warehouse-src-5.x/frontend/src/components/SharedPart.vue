<script setup>
import {computed,ref,watch} from "vue"
import {state,toast,changed} from "../state.js"
import {loadSocial,localTime,number,partText,social} from "../flows.js"
import Modal from "./Modal.vue"
import ShareForm from "./ShareForm.vue"

const item=state.sharedOffer
const busy=ref(false),error=ref("")
const current=computed(()=>state.inbox?.offers.find(o=>o.kind==="stock"&&o.id===item.id&&o.owner===item.owner))
const valid=computed(()=>current.value && current.value.available===item.available &&
  !!item.offline===!!state.inbox.offline && (item.offline || current.value.pickup===true) &&
  state.inbox.sharedUntil*1000>Date.now())
function close(){if(!busy.value)state.sharedOffer=null}
function refreshIfChanged(){
  if(state.sharedOffer===item && !busy.value && !valid.value){
    state.sharedOffer=null
    toast("好友库存或权限已更新，请重新选择物料。","error")
  }
}
watch(()=>state.inbox,refreshIfChanged,{immediate:true})
async function send(action,payload){
  if(busy.value)return
  if(action!=="pickup"||!valid.value||item.offline||!state.inbox?.shareModes)return refreshIfChanged()
  const profile=state.profileVersion
  busy.value=true
  error.value=""
  try{
    const result=await social(action,payload,{quiet:true})
    if(state.profileVersion!==profile)return
    state.sharedOffer=null
    if(result.credited)changed()
    toast(result.message||("已登记领用 "+number(payload.qty)+" 件"+(result.credited?"，已计入本次备料":"")+"，并通知 "+item.display),result.credited===false?"error":"info")
  }catch(e){error.value=e.message}
  finally{
    if(state.profileVersion===profile){
      await loadSocial(true).catch(()=>{})
      busy.value=false
      refreshIfChanged()
    }
  }
}
</script>
<template>
  <Modal @close="close">
    <div class="shared-context"><svg class="ic"><use href="#i-people"/></svg>
      <span>好友 · @{{item.handle}}</span>
      <span>{{item.sub}}{{item.inferred && item.group!=='shared_other'?'（本机推断）':''}}</span>
    </div>
    <ShareForm v-if="valid&&!item.offline&&state.inbox?.shareModes" :offer="current" :binding="item.binding" :initial="item.initial" :busy="busy" @close="close" @send="send">
      <p v-if="error" class="bad" role="alert">{{error}}</p>
    </ShareForm>
    <template v-else-if="valid">
      <h3>{{item.name}}</h3><p>{{partText(item)}}</p>
      <p>好友可用 <b>{{number(item.available)}}</b> 件</p>
      <p class="notice">{{item.offline?'离线副本 · '+localTime(state.inbox.saved)+' 保存，联网刷新后可领用。':'请先升级好友服务。'}}</p>
      <div class="modal-actions"><button class="btn" @click="close">关闭</button></div>
    </template>
  </Modal>
</template>
