<script setup>
import { computed, ref, shallowRef, onActivated, watch, watchEffect } from "vue"
import { state, go, toast, needLogin } from "../state.js"
import { DESKTOP } from "../api.js"
import { social, localTime } from "../flows.js"
import { needsAttention } from "../shareTerms.js"
import PickupFeed from "../components/PickupFeed.vue"
import CloudStock from "../components/CloudStock.vue"
import Chip from "../components/Chip.vue"
import { useFriendActions } from "../features/friends/useFriendActions.js"
import ContactsTab from "../features/friends/ContactsTab.vue"
import FriendOffers from "../features/friends/FriendOffers.vue"
import LoanRecords from "../features/friends/LoanRecords.vue"
import PublishDialog from "../features/friends/PublishDialog.vue"
import ShareBox from "../features/friends/ShareBox.vue"

const backLabels = { assistant:"返回备料", outbound:"返回核料", purchase:"返回采购", lowstock:"返回补货" }
const profile = state.profileVersion
const active = computed(() => state.page === "friends" && state.profileVersion === profile)
// 失活时停止订阅全局收件箱。保留本页筛选和云库存搜索，重新打开时先接入最新授权。
const data = shallowRef(null)
watchEffect(() => { if (active.value) data.value = state.inbox })
const me = computed(() => state.user?.id)
const error = computed(() => data.value?.offline || state.socialFailed)
const localOnly = computed(() => !!state.user && !state.user.remote)
const locationText = computed(() => {
  if (localOnly.value) return "仅本机 · 未连接共享站"
  if (state.user?.offline) return "离线仓库 · 只读共享记录"
  const stamp = data.value?.at && new Date(data.value.at).toLocaleTimeString("zh-CN", {hour:"2-digit",minute:"2-digit"})
  return (data.value?.server || "共享站") + " · " + (error.value ? "离线" : stamp ? "上次刷新 " + stamp : "正在连接")
})
const friends = computed(() => data.value?.friends.filter(f => f.state === "friends") || [])
const mine = computed(() => data.value?.offers.filter(o => o.owner === me.value) || [])
const view = computed(() => error.value ? "find" : state.friendsTab)
const tabsShown = computed(() => {
  if (error.value) return []
  const actionable = data.value?.loans.filter(l => needsAttention(l, me.value)).length || 0
  const incoming = data.value?.friends.filter(f => f.state === "pending" && f.created_by !== me.value).length || 0
  return [["find", "找物料", 0], ["loans", "共享记录", actionable], ["mine", "我的共享箱", data.value?.pending.length || 0],
    ["contacts", "好友", incoming], ["cloud", "我的云库存", 0]]
})

// 切换分栏只销毁对应视图，未发送的好友码和查询条件留在当前仓库的页面内。
const code = ref(""), inviteOpen = ref(false)
const contact = ref(""), limit = ref(60)
const history = ref(false), recordFilter = ref("all"), recordSearch = ref("")
const publication = ref(null)
function resetRecords() {
  recordFilter.value = "all"
  recordSearch.value = ""
}
watch(history, resetRecords)
watch([() => state.friendsQuery, contact], () => { limit.value = 60 })
watch(() => state.borrowItem, item => { if (item) contact.value = "" })
watch(data, inbox => {
  if (!inbox || inbox.offline) publication.value = null
  if (contact.value && !inbox?.friends.some(f => f.id === contact.value)) contact.value = ""
})

function clearSearch() {
  state.friendsQuery = ""
  state.borrowItem = null
  state.borrowBinding = null
  contact.value = ""
}
function findByFriend(id) {
  clearSearch()
  contact.value = id
  state.friendsTab = "find"
}
function afterAction(action, result) {
  const settled = result.state === "completed"
  if (result.credited) clearSearch()
  if (settled) history.value = true
  if (action === "pickup" || action === "apply") {
    resetRecords()
    history.value = settled
    if (active.value) state.friendsTab = "loans"
  }
  if (["publish", "withdraw", "retry"].includes(action)) {
    publication.value = null
    if (active.value) state.friendsTab = "mine"
  }
}
const { busy, refresh, run, previewDirect } = useFriendActions(active, error, afterAction)
watch(() => active.value && state.shareItem, item => {
  if (!item || !state.user || state.user.offline || data.value?.offline) return
  publication.value = { initial:item }
  state.shareItem = null
}, { immediate:true })
onActivated(() => { if (state.user && !busy.value) refresh() })

function toggleCloud(enabled) {
  const text = enabled ? "同步可用物料的型号、品牌、封装、规格、分类和数量到当前好友服务，供本人在线查看？好友权限保持不变。"
    : "停止私有同步？已向好友开放的库存仍会按权限同步。若需停止对外共享，请在好友页暂停全部共享。"
  return run("private_stock", { enabled }, enabled ? "已开启私有同步" : "已关闭私有同步", text)
}
async function host() {
  try { await window.pywebview.api.friends_host(); toast("已打开好友服务窗口，请选择监听地址") }
  catch { toast("请打开软件目录中的「启动好友服务」", "error") }
}
</script>

<template>
<section class="friends-page">
  <div class="page-title">
    <div><h1>好友共享</h1><p class="service-location">{{state.user?locationText:"添加好友后，可按人设置库存权限和离线访问。"}}</p></div>
    <div v-if="state.user&&!state.user.offline" class="actions">
      <button v-if="backLabels[state.friendSource]" class="btn" @click="go(state.friendSource)">← {{backLabels[state.friendSource]}}</button>
      <button class="btn" :disabled="busy" @click="refresh(true)"><svg class="ic"><use href="#i-refresh"/></svg>刷新</button>
      <button class="btn btn-blue" :disabled="!!error" @click="state.friendsTab='contacts'">＋ 添加好友</button>
    </div>
  </div>
  <div v-if="!state.user" class="friend-intro">
    <div class="station"><div><small>TuangParts</small><h2>好友共享站</h2><p>连接常在线的共享站后，你的电脑关机时好友也能查料、提交申请。</p><button class="btn primary-paper" @click="needLogin()">{{state.device?.setup?"开通站主账号":"登录 / 注册"}}</button></div><Chip/></div>
    <div class="row-title"><h2>如何共享物料</h2></div>
    <div class="steps">
      <div><span class="glyph"><svg class="ic"><use href="#i-plug"/></svg></span><b>连接好友服务</b><p>{{state.device?.server?"这台电脑已经配对服务器。开通站主账号后，直接使用原库存。":"使用邀请链接注册，或打开「连接好友服务」粘贴邀请。"}}</p></div>
      <div><span class="glyph"><svg class="ic"><use href="#i-people"/></svg></span><b>互加好友</b><p>生成一次性注册邀请，好友注册后由你通过申请。已有账号可交换好友码。</p></div>
      <div><span class="glyph teal"><svg class="ic"><use href="#i-package"/></svg></span><b>设置共享范围</b><p>默认仅开放共享箱。可单独允许好友查有无、看可用数或离线查看。也可以允许好友直接登记领用。</p></div>
    </div>
    <div class="actions"><button v-if="DESKTOP" class="link" @click="host">另建局域网服务</button><small>打开「允许直接领用」后，好友无需申请，领用记录会自动同步。</small></div>
  </div>
  <template v-else>
    <div v-if="localOnly" class="sheet row-title local-account">
      <div><h2>想和另一台电脑共享？</h2><p>本机好友码只在这台电脑有效。用对方的邀请链接注册，或登录已有的共享站账号。</p></div>
      <button class="btn btn-blue" :disabled="busy" @click="needLogin('friends',true)">用邀请连接共享站</button>
    </div>
    <div v-if="error" class="notice">
      <b>{{error}}</b>
      <p v-if="data?.expires">只读副本 · {{localTime(data.saved)}} 保存，{{localTime(data.expires)}} 到期。只显示允许离线查看的好友，实际数量以重新联网为准。</p>
      <p v-else>本机没有仍在有效期内的离线授权。个人仓库仍可使用。</p>
      <button v-if="state.user.offline" class="link" @click="needLogin()">我的账号</button>
    </div>
    <p v-if="data?.warning" class="notice">{{data.warning}}</p>
    <div v-if="tabsShown.length" class="tabbar" role="group" aria-label="共享视图"><button v-for="[id,label,n] in tabsShown" :key="id" :class="{current:view===id}" :aria-pressed="view===id" @click="state.friendsTab=id">{{label}}<em v-if="n">{{n}}</em></button></div>
    <template v-if="data">
      <PickupFeed :records="data.loans" :busy="busy" @read="run('read_pickups',{ids:$event},'已标记为已读')"/>
      <div v-if="data.syncIssues?.length" class="notice" role="alert">
        <b>领用已在服务器登记，以下库存需要核对</b>
        <p v-for="x in data.syncIssues" :key="x.id">{{x.name}} × {{x.qty}} · {{x.reason}}</p>
        <small>请在原仓库核对可用数及项目预留，修正后点刷新。请勿重复出库。</small>
      </div>
      <div v-if="data.pending.length" class="notice">
        <b>本机待同步</b><p>个人库存已锁定。连接恢复后在这里重试，避免再次转入。</p>
        <div v-for="j in data.pending" :key="j.id" class="line"><span>{{j.name}} × {{j.qty}} · {{j.kind==='publish'?'转入':j.kind==='direct'?'定向共享':'取回'}}</span><button class="btn btn-sm" :disabled="busy||!!error" @click="run('retry',{id:j.id},'已重试')">重试</button></div>
      </div>
      <div v-if="error&&!data.expires" class="panel blank">需要对方在「好友 → 设置权限」中允许离线查看，并在服务在线时刷新一次。</div>
      <CloudStock v-else-if="view==='cloud'" :api="social" :meta="data.catalog" :busy="busy" @toggle="toggleCloud"/>
      <FriendOffers v-else-if="view==='find'" v-model:contact="contact" v-model:limit="limit"
        :data="data" :me="me" :friends="friends" :local-only="localOnly" :busy="busy" :error="!!error" :run="run"
        @clear="clearSearch" @contacts="state.friendsTab='contacts'"/>
      <ContactsTab v-else-if="view==='contacts'" v-model:code="code" v-model:invite-open="inviteOpen"
        :data="data" :me="me" :friends="friends" :mine="mine" :local-only="localOnly" :busy="busy" :run="run"
        @find="findByFriend"/>
      <ShareBox v-else-if="view==='mine'" :mine="mine" :data="data" :busy="busy" :error="!!error" :run="run"
        @publish="publication={}"/>
      <LoanRecords v-else v-model:history="history" v-model:filter="recordFilter" v-model:search="recordSearch"
        :entries="data.loans" :me="me" :busy="busy" :error="!!error" :run="run" :preview-direct="previewDirect"/>
    </template>
    <p v-else-if="busy" class="blank">正在读取好友与共享记录…</p>
  </template>
  <PublishDialog v-if="publication" :initial="publication.initial" :busy="busy" :run="run" @close="publication=null"/>
</section>
</template>
<style scoped>
.local-account{margin:0 0 16px;gap:14px;flex-wrap:wrap;border-color:var(--accent-line);background:var(--accent-soft)}
.local-account p{margin:6px 0 0;line-height:1.6;font-size:var(--fs-sm)}
.local-account>div{flex:1 1 280px}
.local-account p{color:var(--text-2)}
.service-location{overflow-wrap:anywhere}
</style>
