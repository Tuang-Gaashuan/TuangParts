<script setup>
import { computed, ref, watch } from "vue"
import { state, toast } from "../../state.js"
import { localTime, partText } from "../../flows.js"
import { partFilter } from "../../partSearch.js"
import Modal from "../../components/Modal.vue"
import ShareForm from "../../components/ShareForm.vue"

const props = defineProps({
  data: Object, me: String, friends: Array, busy: Boolean,
  localOnly: Boolean, error: Boolean, run: Function
})
defineEmits(["clear", "contacts"])
const contact = defineModel("contact", { type:String, required:true })
const limit = defineModel("limit", { type:Number, required:true })
const borrow = ref(null)
const offers = computed(() => {
  const filter = partFilter(state.friendsQuery)
  const automatic = state.borrowItem && state.friendsQuery === state.borrowItem.name
  return props.data.offers.filter(o => o.owner !== props.me && (!contact.value || o.owner === contact.value)
    && ((automatic && o.fit?.rank < 3) || filter(o)))
    .sort((a,b) => (a.fit?.rank ?? 3) - (b.fit?.rank ?? 3))
})

// 刷新后权限或库存已变，旧申请需要重新选择。
watch(() => props.data, data => {
  const current = borrow.value
  if (current && (data.offline || !data.offers.some(o => o.id === current.id && o.owner === current.owner
      && o.available === current.available && !!o.pickup === !!current.pickup))) borrow.value = null
})
function chooseOffer(offer) {
  if (!props.data.shareModes) return toast("好友服务版本较旧，请先升级服务再发起共享。","error")
  borrow.value = offer
}
function send(action, payload) {
  return props.run(action, payload, action === "pickup" ? "已登记并通知好友" : "申请已发出")
}
</script>

<template>
  <div>
    <div v-if="state.borrowItem" class="notice notice-info">
      <b>正在查找 {{state.borrowItem.name}} × {{state.borrowItem.qty}}</b>
      <p>{{partText(state.borrowItem)}} · 已包含等值写法，结果按参数匹配程度排序。申请前请核对规格。</p>
    </div>
    <div class="actions breathing loan-filter">
      <input v-model="state.friendsQuery" type="search" class="grow" placeholder="搜型号、封装、规格或好友" aria-label="搜索好友库存">
      <select v-model="contact" aria-label="筛选好友"><option value="">全部好友</option><option v-for="f in friends" :key="f.id" :value="f.id">{{f.display}} @{{f.handle}}</option></select>
      <button class="btn" @click="$emit('clear')">清除筛选</button>
    </div>
    <div class="panel">
      <div class="row-title"><h2>好友物料 <small>{{offers.length}}</small></h2><small>{{friends.length}} 位好友</small></div>
      <div v-if="offers.length" class="scroll-x">
        <table class="flat friendly-table"><thead><tr><th>名称 / 型号</th><th>封装</th><th>规格</th><th>好友</th><th>可用数量</th><th></th></tr></thead>
        <tbody><tr v-for="o in offers.slice(0,limit)" :key="o.id">
          <td data-caption="型号"><b>{{o.name}}</b><small>{{o.brand}}</small></td><td data-caption="封装">{{o.package||"—"}}</td><td data-caption="规格" class="wrap">{{o.spec||"—"}}<small v-if="o.fit&&state.borrowItem" :class="o.fit.rank===0?'good':o.fit.rank===2?'bad':'warn'">{{o.fit.note}}</small></td>
          <td data-caption="好友">{{o.display}}<small>@{{o.handle}}</small></td><td data-caption="可用数量"><b class="good">{{o.available===undefined?'有货':o.available+' 件'}}</b><small>{{o.kind==='stock'?'库存 · '+localTime(o.updated):'共享箱'}}</small></td>
          <td data-caption=""><button class="btn btn-blue btn-sm" :disabled="busy||!!error||!!state.borrowItem&&o.fit?.rank===2" @click="chooseOffer(o)">{{error?"只读":state.borrowItem&&o.fit?.rank===2?"参数冲突":o.pickup?"直接领用":"申请共享"}}</button></td>
        </tr></tbody></table>
      </div>
      <div v-if="offers.length>limit" class="line"><button class="link" @click="limit+=100">显示更多（还有 {{offers.length-limit}} 条）</button></div>
      <div v-if="!offers.length" class="blank"><b>{{friends.length?"没有符合条件的物料":"先加一位好友"}}</b>
        <p>{{friends.length?"试试简短的型号或封装，或请好友确认共享权限。":localOnly?"跨电脑共享请先连接共享站。":"双方需使用同一共享站。用邀请注册后会自动发出申请。"}}</p>
        <button v-if="!friends.length" class="link" @click="$emit('contacts')">{{localOnly?'查看本机账号':'查看好友与申请'}} →</button>
      </div>
    </div>
  </div>
  <Modal v-if="borrow" @close="!busy&&(borrow=null)">
    <ShareForm :offer="borrow" :binding="state.borrowItem&&borrow.fit?.rank===0?state.borrowBinding:null"
      :initial="state.borrowItem?.qty" :verify-fit="!!state.borrowItem" :busy="busy"
      @send="send" @close="borrow=null"/>
  </Modal>
</template>
