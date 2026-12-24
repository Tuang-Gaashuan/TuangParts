<script setup>
import { watch, onBeforeUnmount } from "vue"
import { state } from "../../state.js"
import { localTime, partText } from "../../flows.js"
import Modal from "../../components/Modal.vue"

const props = defineProps({ borrowReport:Object })
const emit = defineEmits(["close", "open"])

// 仅展开核对结果期间订阅授权变化和到期时间，关闭后不再扫描好友列表。
watch(() => JSON.stringify([state.inbox?.sharedVersion, state.inbox?.offline, state.inbox?.expires,
  state.inbox?.friends?.map(f => [f.id, f.received])]), () => emit("close"))
const expires = props.borrowReport.expires
const timer = expires && setTimeout(() => emit("close"), Math.max(0, expires * 1000 - Date.now()))
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <Modal wide @close="$emit('close')">
    <div class="row-title"><h3>整单找好友</h3><button class="iconbtn" aria-label="关闭" @click="$emit('close')">×</button></div>
    <p>共缺 {{borrowReport.needs.length}} 行，{{borrowReport.matched}} 行有匹配，{{borrowReport.covered}} 行数量够用。</p>
    <p class="notice" v-if="borrowReport.offline">{{borrowReport.expires?'正在查阅 '+localTime(borrowReport.saved)+' 的离线副本，联网后才能申请。':'好友服务离线，暂时没有可查的授权副本。'}}</p>
    <p class="hint">同一批物料只分配一次。普通库存为参考数量，仅显示有货的物料不计入件数。BOM 留在本机，未提交共享申请。</p>
    <div class="pick-list review-list">
      <div v-for="(r,i) in borrowReport.results" :key="i" class="line">
        <div class="spacer"><b>{{borrowReport.needs[i].name}} × {{borrowReport.needs[i].qty}}</b>
         <small>{{partText(borrowReport.needs[i])}}</small>
         <small v-if="r.available" class="good">{{r.offers.map(o=>o.owner+' @'+o.handle+' × '+o.qty+(o.stock?'（库存参考）':'')).join('，')}}</small>
         <small v-if="r.ask.length" class="good">{{r.ask.map(o=>o.owner+' @'+o.handle).join('、')}} 有货，数量需询问</small>
         <small v-if="r.review" class="warn">{{r.review}} 项参数需要核对，未计入可申请数量</small>
        </div>
        <span class="tag" :class="r.missing?'amber':'green'">{{r.offers.some(o=>o.stock)?'参考':'可申请'}} {{r.available}} · 仍缺 {{r.missing}}</span>
        <button class="btn btn-sm" @click="$emit('open',i)">{{borrowReport.offline?"查阅副本":r.available||r.review||r.ask.length?"查看并申请":"查找"}}</button>
      </div>
    </div>
    <div class="modal-actions"><button class="btn" @click="$emit('close')">返回核料</button></div>
  </Modal>
</template>
