<script setup>
import { ref } from "vue"
import { state, toast } from "../../state.js"
import { social, grantNames, localTime } from "../../flows.js"
import { friendCode } from "../../friendCodes.js"
import Grant from "../../components/Grant.vue"
import Invites from "../../components/Invites.vue"

const props = defineProps({
  data: Object, localOnly: Boolean, me: String, friends: Array, mine: Array,
  busy: Boolean, run: Function
})
defineEmits(["find"])
const code = defineModel("code", { type: String, required: true })
const inviteOpen = defineModel("inviteOpen", { type: Boolean, required: true })
const friendError = ref("")
const grant = ref(null)

async function addFriend() {
  if (props.busy) return
  friendError.value = ""
  try {
    const address = friendCode(code.value)
    if (address === state.user.code.toUpperCase()) throw Error("这是你自己的好友码，请填写对方的好友码。")
    const result = await props.run("add", {code:address}, "已发送好友申请", "", message => {
      friendError.value = message
    })
    if (result) code.value = ""
  } catch (e) { friendError.value = e.message }
}

async function saveGrant(payload) {
  if (await props.run("grant", payload, "好友权限已更新")) grant.value = null
}

async function copy() {
  try {
    await navigator.clipboard.writeText(state.user.code)
    toast("已复制好友码")
  } catch {
    const input = document.getElementById("mycode")
    if (!input) return
    input.select()
    toast(document.execCommand("copy") ? "已复制好友码" : "已选中好友码，请按 Ctrl+C")
  }
}
</script>

<template>
  <div class="panels">
    <div v-if="data.user?.admin" class="sheet invites-host">
      <div class="row-title"><div><h2>邀请好友加入共享站</h2><small>朋友第一次来？发注册链接，注册后会自动申请加你。</small></div>
       <button class="btn btn-blue" @click="inviteOpen=!inviteOpen">{{inviteOpen?"收起邀请":"邀请新朋友注册"}}</button></div>
      <Invites v-if="inviteOpen" :api="social" :origin="data.server"/>
    </div>
    <div class="sheet split">
      <div><h3>{{localOnly?'本机好友码 · 仅此电脑有效':'我的好友码 · 仅本站有效'}}</h3><div class="actions"><input id="mycode" class="mono" :value="state.user.code" readonly aria-label="我的好友码" @click="$event.target.select()"><button class="btn" @click="copy">复制</button></div></div>
      <form @submit.prevent="addFriend"><h3>{{localOnly?'添加本机账号':'添加本站好友'}}</h3>
        <div class="actions"><input v-model.trim="code" :disabled="busy" @input="friendError=''" maxlength="512" placeholder="对方的 12 位好友码" required autocomplete="off" spellcheck="false"><button class="btn btn-blue" :disabled="busy||!code">发送申请</button></div>
        <p v-if="friendError" class="bad code-error" role="alert">{{friendError}}</p>
      </form>
    </div>
    <div class="panel">
      <div class="row-title"><h2>好友与申请 <small>默认仅开放共享箱</small></h2>
        <button v-if="friends.some(f=>f.given?.level)" class="link" :disabled="busy" @click="run('pause',{},'已停止向现有好友共享','将现有好友全部改为仅联系，取消未同意的申请，并停止向好友提供普通库存？私有同步不受影响。已获准的离线副本在重新连接服务刷新或到期后失效。')">暂停全部共享</button>
      </div>
      <p class="info-line" v-if="data.catalog">我的普通库存 · {{data.catalog.local?'本机自动同步':'由另一台设备维护'}} · {{localTime(data.catalog.stamp)}} 更新。本人下线后，好友服务仍按权限提供上次内容。</p>
      <p class="info-line" v-else>每位好友单独授权。想让对方直接登记用量，在「设置权限」开启「允许直接领用」。</p>
      <div class="line" v-for="f in data.friends" :key="f.id">
        <span class="avatar">{{f.display[0]}}</span><div class="spacer"><b>{{f.display}}</b><small>@{{f.handle}}</small></div>
        <div class="spacer" v-if="f.state==='friends'"><b>我开放 · {{grantNames[f.given?.level??1]}}</b> <span class="tag green" v-if="f.given?.pickup">免审批</span> <span class="tag green" v-if="f.given?.cache">离线 24h</span>
          <small>对方开放 · {{grantNames[f.received?.level??1]}}{{f.received?.pickup?' · 免审批':''}}{{f.received?.cache?' · 可离线':''}}</small></div>
        <template v-if="f.state==='friends'">
          <button class="btn btn-sm" :disabled="busy||!f.given" @click="grant=f">设置权限</button>
          <button class="link" @click="$emit('find',f.id)">查看共享</button>
          <button class="btn btn-sm btn-ghost" :disabled="busy" @click="run('remove',{id:f.id},'已移除好友','移除好友将撤销双方权限。已获准的离线副本在重新连接服务刷新或到期时失效。已同意的申请仍可继续交接。')">移除</button>
        </template>
        <template v-else-if="f.created_by!==me"><span class="tag">请求加为好友</span>
          <button class="btn btn-sm btn-blue" :disabled="busy" @click="run('accept',{id:f.id},'已成为好友')">通过</button>
          <button class="link" :disabled="busy" @click="run('remove',{id:f.id},'已拒绝')">拒绝</button>
        </template>
        <template v-else><small>等待对方通过</small><button class="link" :disabled="busy" @click="run('remove',{id:f.id},'已撤销申请')">撤销</button></template>
      </div>
      <div v-if="!data.friends.length" class="blank">还没有好友申请</div>
    </div>
  </div>
  <Grant v-if="grant" :person="grant" :mine="mine" :catalog="data.catalog" :busy="busy"
    @close="grant=null" @save="saveGrant"/>
</template>

<style scoped>
.code-error{margin:6px 0 0;line-height:1.6;font-size:var(--fs-sm)}
</style>
