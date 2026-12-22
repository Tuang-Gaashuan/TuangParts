<script setup>
import {ref,computed} from "vue"
import ShareMode from "./ShareMode.vue"
import {requestId} from "../shareTerms.js"
const props=defineProps({offer:{type:Object,required:true},initial:Number,busy:Boolean,portal:Boolean,verifyFit:Boolean,binding:Object})
const emit=defineEmits(["send","close"])
const qty=ref(Math.min(props.initial||1,props.offer.available??99999999))
const temporary=ref(false),note=ref(""),err=ref("")
const request=requestId()
const credit=ref(true)
const pickup=computed(()=>!!props.offer.pickup)
const stock=computed(()=>props.offer.kind==="stock")
const description=computed(()=>[props.offer.brand,props.offer.package,props.offer.spec].filter(Boolean).join(" · "))
const stamp=computed(()=>new Date(props.offer.updated*1000).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}))
function send(){
  if(props.busy)return
  const o=props.offer
  if(!/^[1-9]\d{0,7}$/.test(String(qty.value))||qty.value>(o.available??99999999)){
    err.value="请核对数量，不能超过当前可用数。";return
  }
  err.value=""
  emit("send",pickup.value?"pickup":"apply",{
    kind:stock.value?"stock":"box",mode:temporary.value?"loan":"share",owner:o.owner,id:o.id,
    qty:qty.value,note:note.value.trim(),requestId:request,
    ...(props.binding && credit.value && pickup.value && !temporary.value ? {projectBinding:props.binding}:{})
  })
}
</script>
<template>
  <form class="share-form" @submit.prevent="send">
    <component :is="portal?'h2':'h3'" id="dialogTitle">{{pickup?'登记领用':'向 '+offer.display+' 申请共享'}}</component>
    <div class="item-summary">
      <b>{{offer.name}}</b><span>{{description}}</span>
      <small>{{pickup?offer.display+' · ':''}}{{stock?'普通库存 · '+stamp+' 同步':'共享箱'}} · {{offer.available==null?'有货':('可用 '+offer.available+' 件')}}</small>
    </div>
    <p v-if="verifyFit&&offer.fit?.rank" class="notice">{{offer.fit.note}}，请先与好友核对。</p>
    <label class="share-field">{{pickup?'领用数量':'申请数量'}}<input v-model.number="qty" required type="number" inputmode="numeric" min="1" :max="Math.min(99999999,offer.available??99999999)" step="1" :disabled="busy"></label>
    <ShareMode v-model="temporary" :pickup="pickup" :disabled="busy"/>
    <label v-if="binding&&pickup&&!temporary" class="inline">
      <input v-model="credit" type="checkbox" :disabled="busy">
      计入「{{binding.name||'临时需求'}}」第 {{binding.rowIndex+1}} 行，抵扣本次缺口
    </label>
    <label class="share-field">{{portal?'留言':'给好友的留言'}}<input v-model="note" maxlength="160" :disabled="busy" :placeholder="temporary?'用途或预计归还时间（可选）':pickup?'例如，用于电源板（可选）':'用途或交接时间（可选）'"></label>
    <p class="share-hint" v-if="pickup">好友已授权，无需审批。拿到实物后再确认，系统会扣减 {{qty||0}} 件并通知对方。</p>
    <p class="share-hint" v-else>{{stock?'好友同意前不会扣减或锁定库存。':'提交后会暂时锁定数量，取消后释放。'}}</p>
    <p v-if="err" class="bad error" role="alert">{{err}}</p><slot/>
    <div :class="portal?'actions':'modal-actions'">
      <button type="button" :class="portal?'':'btn'" :disabled="busy" @click="emit('close')">{{portal?'返回':'取消'}}</button>
      <button type="submit" :class="portal?'primary':'btn btn-blue'" :disabled="busy">{{busy?'正在提交…':pickup?'确认已领用':'提交申请'}}</button>
    </div>
  </form>
</template>
<style scoped>
.share-form{display:grid;gap:15px;min-width:0;overflow-wrap:anywhere}
.share-form>*{min-width:0;margin:0}
.share-form .share-field{display:grid;gap:7px;font-size:14px}
.share-field input{width:100%;min-width:0}
.item-summary{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 10px;line-height:1.5}
.item-summary b{font-size:17px}
.item-summary small{flex-basis:100%;color:var(--text-2,#526e65)}
.share-hint{font-size:13px;line-height:1.65;color:var(--text-2,#415e55)}
.share-form .modal-actions{margin-top:0}
</style>
