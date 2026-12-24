<script setup>
import { computed, ref, onDeactivated, onBeforeUnmount } from "vue"
import { state } from "../../state.js"
import { partText } from "../../flows.js"
import {
  shareStates as labels, finished as done, modeName, terms,
  shareActions as words, shareMessage, availableActions, needsAttention
} from "../../shareTerms.js"
import Modal from "../../components/Modal.vue"

const props = defineProps({
  entries: Array, me: String, busy: Boolean, error: Boolean, run: Function, previewDirect: Function
})
const history = defineModel("history", { type: Boolean, required: true })
const recordSearch = defineModel("search", { type: String, required: true })
const recordFilter = defineModel("filter", { type: String, required: true })
const direct = ref(null)
const records = computed(() => props.entries.filter(loan => history.value === done(loan)))
const loans = computed(() => {
  const q = recordSearch.value.trim().toLowerCase()
  return records.value.filter(loan => {
    if (recordFilter.value === "mine" && loan.owner !== props.me) return false
    if (recordFilter.value === "received" && loan.owner === props.me) return false
    if (recordFilter.value === "todo" && !needsAttention(loan, props.me)) return false
    return !q || [loan.name, partText(loan), loan.owner_name, loan.borrower_name, loan.owner_handle,
      loan.borrower_handle, loan.note].join(" ").toLowerCase().includes(q)
  })
})

function resetRecords() {
  recordFilter.value = "all"
  recordSearch.value = ""
}
const actions = loan => availableActions(loan, props.me)
const loanTime = loan => new Date(loan.updated * 1000).toLocaleString("zh-CN", { hour12: false })

// 浏览器与桌面桥均可能迟到返回。离开记录页后不再弹出旧的扣库确认。
let previewId = 0
function dismiss() {
  previewId++
  direct.value = null
}
onDeactivated(dismiss)
onBeforeUnmount(dismiss)

async function act(loan, action) {
  if (action === "direct") {
    const id = ++previewId
    const result = await props.previewDirect(loan)
    if (id !== previewId || !result || state.page !== "friends" || props.error) return
    if (props.entries.some(l => l.id === loan.id && actions(l).includes("direct"))) {
      direct.value = { l: loan, ...result }
    }
    return
  }
  const text = words[action] + " · " + modeName(loan) + " · " + loan.name + " × " + loan.qty
    + "\n" + shareMessage(loan, action)
  props.run(action, { id: loan.id, mode: loan.mode || "loan" }, words[action] + "成功", text)
}

async function confirmDirect() {
  const { l, digest, mode } = direct.value
  if (await props.run("direct", { id:l.id, digest, mode }, "已同意共享")) dismiss()
}
</script>

<template>
  <div class="panel record-panel">
    <div class="row-title"><h2>共享记录 <small>{{loans.length}} / {{records.length}}</small></h2><div class="mode-seg"><button :class="{active:!history}" @click="history=false">进行中</button><button :class="{active:history}" @click="history=true">已结束</button></div></div>
    <div class="actions record-filter" v-if="records.length">
      <input type="search" class="grow" v-model="recordSearch" placeholder="搜索物料、好友或留言" aria-label="搜索共享记录">
      <select v-model="recordFilter" aria-label="筛选共享记录">
        <option value="all">所有记录</option><option value="mine">我提供的</option><option value="received">我申请或领用的</option>
        <option v-if="!history" value="todo">需要我处理</option>
      </select>
      <button v-if="recordSearch||recordFilter!=='all'" class="link" @click="resetRecords">清除筛选</button>
    </div>
    <div v-for="l in loans" :key="l.id" class="line loan">
      <span :class="['tag',l.owner===me?'':'green']">{{l.owner===me?"我提供":l.pickup?"我领用":"我申请"}}</span>
      <div class="spacer"><b>{{l.name}} × {{l.qty}}</b> <span v-if="l.pickup" class="tag">免审批</span> <span class="tag" :class="l.mode==='share'?'green':'amber'">{{modeName(l)}}</span> <span v-if="l.direct&&l.state==='asking'" class="tag">未扣库存</span><small>{{partText(l)}}</small>
        <small>{{l.owner===me?l.borrower_name+' @'+l.borrower_handle:l.owner_name+' @'+l.owner_handle}} · {{loanTime(l)}}</small>
        <p v-if="l.note">{{l.note}}</p>
      </div>
      <span class="tag" :class="{'amber':!done(l)}">{{labels[l.state]}}</span>
      <div class="actions"><button v-for="a in actions(l)" :key="a" :disabled="busy||!!error" class="btn btn-sm" :class="{'btn-blue':['direct','approve','receive','return','confirm'].includes(a)}" @click="act(l,a)">{{words[a]}}</button></div>
    </div>
    <div v-if="!loans.length&&records.length" class="blank">没有符合条件的共享记录<button class="link" @click="resetRecords">显示全部</button></div>
    <div v-else-if="!loans.length" class="blank">暂无{{history?"已结束":"进行中"}}的共享记录</div>
  </div>
  <Modal v-if="direct" @close="direct=null">
   <h3>核对取料库位</h3>
   <p><b>{{direct.l.name}} × {{direct.l.qty}}</b> · 提供给 {{direct.l.borrower_name}} @{{direct.l.borrower_handle}}</p>
   <p class="hint">{{partText(direct.l)}}</p>
   <div class="pick-list">
    <div v-for="(x,i) in direct.picks" :key="i" class="line"><b>{{x.location||'未标库位'}}</b><span>{{x.sub}}</span><b>{{x.qty}} 件</b></div>
   </div>
   <p class="hint">已排除项目预留。确认后从以上库位扣减，仅本次申请人可接收。</p>
   <p class="notice">{{terms(direct.l)}}</p>
   <p class="hint" v-if="direct.mode==='loan'">确认收回后，在「我的共享箱」中放回原库位。</p>
   <div class="modal-actions"><button class="btn" @click="direct=null">取消</button><button class="btn btn-blue" :disabled="busy||!!error" @click="confirmDirect">确认共享</button></div>
  </Modal>
</template>
