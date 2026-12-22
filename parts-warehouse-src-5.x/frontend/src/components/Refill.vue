<script setup>
import {ref} from "vue";
import Modal from "./Modal.vue";
import {post} from "../api.js";
import {toast,changed} from "../state.js";
import {quantity} from "../flows.js";
const props=defineProps({item:Object}), emit=defineEmits(["close"]);
const limit=ref(props.item.floor||props.item.threshold||10),busy=ref(false);
async function save(remove=false){
 if(busy.value||!remove&&!quantity(limit.value))return;
 busy.value=true;
 try{
   const {pausedOnRemove}=await post("/api/restock",{sub:props.item.sub,key:props.item.key,threshold:limit.value,remove});
   toast(pausedOnRemove?"已取消常备并暂停领空提醒，可在「已暂停」恢复":remove?"已取消常备提醒":"已保存常备提醒");
   changed();emit("close");
 }catch{}finally{busy.value=false}
}
</script>
<template>
  <Modal @close="emit('close')">
    <h3>常备料提醒</h3>
    <form class="stack" @submit.prevent="save()">
      <p>{{item.name}} · {{item.package||item.sub}} · {{item.location||"无库位"}}</p>
      <label>可用量低于多少件时提醒<input data-initial-focus type="number" min="1" v-model.number="limit" required></label>
      <p class="hint">可用量会扣除项目预留，库存用完仍会提醒。改名或更换库位时可选择下限随料移动，或旧位置继续常备。</p>
      <div class="modal-actions">
        <button class="btn btn-ghost" v-if="item.floor||item.pinned" type="button" :disabled="busy" @click="save(true)">取消常备</button>
        <button class="btn" type="button" @click="emit('close')">返回</button>
        <button class="btn btn-blue" :disabled="busy||!quantity(limit)">保存提醒</button>
      </div>
    </form>
  </Modal>
</template>
