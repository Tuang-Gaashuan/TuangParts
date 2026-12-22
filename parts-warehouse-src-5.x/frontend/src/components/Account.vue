<script setup>
import {ref,reactive,onMounted,computed,watch} from "vue";
import {state,uiGet,uiSet,toast,setProfile,ask} from "../state.js";
import {social,flushCart} from "../flows.js";
import {DESKTOP} from "../api.js";
import Modal from "./Modal.vue";
import {parseInvite} from "../friendCodes.js";
const savedSite=()=>uiGet("friends_server")||state.device?.suggested||"";
const joining=ref(state.authJoin);
const switching=computed(()=>joining.value&&!!state.user&&!state.user.remote);
const remember=ref(uiGet("keep_device","1")!=="0"),personal=ref(!!state.device?.server&&!joining.value);
const reg=ref(joining.value||!!state.device?.setup||!!(state.device?.suggested&&!uiGet("friends_server")));
const busy=ref(false),remote=ref(true),error=ref("");
const enroll=computed(()=>personal.value&&reg.value&&state.device?.setup);
const form=reactive({handle:"",display:"",server:state.device?.server||savedSite(),password:"",invite:""});
const canRemember=computed(()=>remote.value && !device.value && state.device?.canRemember &&
 (personal.value||!form.server.trim()||/^https:\/\//i.test(form.server.trim())));
function changeRemember(){uiSet("keep_device",remember.value?"1":"0")}
const editMode=ref(false);
watch(()=>state.device,d=>{
 if(!d||editMode.value||form.password||form.invite||form.handle||state.user)return;
 if(d.server&&!joining.value){personal.value=true;reg.value=!!d.setup;form.server=d.server}
 else if(d.suggested&&!form.server){form.server=d.suggested;reg.value=true}
});
const localProfiles=ref([]),device=ref(false),enabled=ref(false),editKey=ref(false),pass=ref(""),again=ref(""),pid=ref("");
onMounted(async()=>{
 try{
   if(state.user?.remote)enabled.value=(await social("local_status")).enabled;
   if(!state.user){localProfiles.value=(await social("local_list")).profiles;pid.value=localProfiles.value[0]?.id||""}
 }catch(e){error.value=e.message}
});
function mode(kind){
 editMode.value=true;
 personal.value=kind==="personal";
 remote.value=personal.value||kind==="remote";device.value=kind==="local";error.value="";reg.value=!!(personal.value&&state.device?.setup);
 form.server=personal.value?state.device.server:savedSite();
 form.handle="";form.display="";form.password="";form.invite="";pass.value="";again.value="";
}
function joinSite(){
 joining.value=true;mode("remote");reg.value=true;
 form.server=state.device?.server||savedSite();
}
async function localAccess(disable=false){
 if(!disable&&(pass.value.length<8||pass.value!==again.value))return error.value="请输入相同的口令，至少 8 位";
 if(disable&&!await ask("关闭这台电脑上的离线访问？之后必须连接好友服务才能重新打开本仓库。",{okText:"关闭离线访问"}))return;
 busy.value=true;error.value="";
 try{
  const r=await social(disable?"local_disable":"local_set",disable?{}:{passphrase:pass.value},{quiet:true});
  enabled.value=r.enabled;pass.value="";again.value="";editKey.value=false;
  toast(enabled.value?"已启用本机离线访问":"已关闭本机离线访问");
 }catch(e){error.value=e.message}finally{busy.value=false}
}
async function forget(){
 if(busy.value)return
 busy.value=true
 try{await social("forget");state.device.saved=false;remember.value=false;changeRemember();toast("已取消本机自动登录")}
 catch(e){error.value=e.message}finally{busy.value=false}
}
function pasteInvite(e){
 const data=e.clipboardData?.getData("text")||"";
 if(!/https?:\/\//i.test(data))return;
 e.preventDefault();
 try{
  const parsed=parseInvite(data);
  if(!parsed)throw Error("请粘贴以 HTTPS 开头的完整邀请链接。");
  if(personal.value&&parsed.server!==state.device?.server)throw Error("这是其他共享站的邀请，请先切换到「其他服务」。");
  if(parsed.server!==form.server){form.password="";form.invite=""}
  editMode.value=true;form.server=parsed.server;error.value="";
  if(parsed.invite){form.invite=parsed.invite;reg.value=true}
 }catch(ex){form.invite="";error.value=ex.message}
}
function changeServer(event){
 editMode.value=true;error.value="";form.password="";form.invite="";
 if(event.target.value.includes("#invite=")){
  try{
   const parsed=parseInvite(event.target.value)
   if(parsed?.invite){form.server=parsed.server;form.invite=parsed.invite;reg.value=true}
  }catch{ /* 保留正在输入的地址，提交时再校验。 */ }
 }
}
function close(){if(!busy.value)state.authOpen=false}
function migration(){
 if(busy.value)return;
 close();
 state.settingsTab="data";
 state.settingsOpen=true;
}
async function togglePaired(){
 const enabled=!state.device?.cloud?.enabled
 if(!await ask(enabled?"把已归类的型号、品牌、封装、规格和可用数同步到已配对服务器？开通站主账号前，其他用户无法查看。":"停止私有同步并移除服务器上尚未认领的库存清单？本机数据不变。",{okText:enabled?"开启同步":"停止同步"}))return
 busy.value=true;error.value=""
 try{state.device.cloud=await social("paired_sync",{enabled},{quiet:true})}
 catch(e){error.value=e.message}
 finally{busy.value=false}
}
async function login(){
  if(busy.value) return;
  if(remote.value&&!form.server.trim()) return error.value="请填写好友服务的连接地址";
  busy.value=true; error.value="";
  try{
    if(!await flushCart())return error.value="请先处理未保存的采购清单";
    if(switching.value&&!await ask("连接成功后将切换到共享站账号的独立仓库。本机账号和已保存的库存会保留，未提交的表单会清空。",{okText:"继续连接"}))return;
    if(device.value){
       const res=await social("local_open",{id:pid.value,passphrase:pass.value},{quiet:true});
       setProfile(res,"home");toast("已离线打开个人仓库");return;
    }
    const server=remote.value?(personal.value?state.device.server:form.server.trim()):"";
    const keep=!!canRemember.value&&remember.value;
    const res=await social(reg.value?"register":"login",{...form,server,remember:keep,enroll:!!enroll.value,invite:remote.value && reg.value?form.invite:"",switchFromLocal:switching.value,requireRemote:remote.value},{quiet:true});
    if(server)uiSet("friends_server",server);
    const showContacts=res.invited||enroll.value||switching.value||joining.value;
    setProfile(res,showContacts?"friends":state.authReturn||"friends");
    if(showContacts)state.friendsTab="contacts";
    if(keep&&!res.user.remembered)toast("登录成功，但未能保存登录状态。下次需重新登录。")
    else toast(res.invited?"已加入共享站，好友申请已自动发出":res.user.primary?"已连接好友服务，继续使用原仓库":res.user.remote?"已连接共享站":"已登录本机账号，仅限这台电脑");
  } catch(e){error.value=e.message}
  finally{ busy.value=false }
}
async function logout(){
  if(!await flushCart()) return error.value="请先处理未保存的采购清单";
  if(!await ask(state.user.primary?"退出后仍可使用这份本机仓库。服务器会按现有授权继续提供最近同步的库存。":"退出后将返回游客仓库，未保存的表单会清空。本地库存与共享记录会保留。",{okText:"退出账号"})) return;
  busy.value=true;
  try{await social("logout");setProfile();toast("已退出账号")}
  catch(e){error.value=e.message}finally{busy.value=false}
}
</script>
<template>
  <Modal @close="close">
    <div class="row-title"><h3>{{state.user&&!switching?"我的账号":enroll?"开通站主账号":device?"离线打开仓库":remote?(reg?"加入共享站":"登录共享站"):(reg?"注册本机账号":"登录本机账号")}}</h3><button class="iconbtn" aria-label="关闭" @click="close">×</button></div>
    <template v-if="state.user&&!switching">
      <div class="identity"><span class="avatar">{{state.user.display[0]}}</span><div><b>{{state.user.display}}</b><small>@{{state.user.handle}}</small></div></div>
      <p class="hint site-name" v-if="state.user.remote">{{state.user.primary?"站主 · 本机原仓库":"个人仓库"}} · {{state.user.server}}<br>本站好友码 <b class="mono">{{state.user.code}}</b></p>
      <div v-if="!state.user.remote" class="site-ready"><b>仅本机 · 未连接共享站</b>
       <p>这个账号的好友码只在本机有效。收到邀请后，可在这里注册或登录共享站。</p>
       <button type="button" class="btn btn-blue" @click="joinSite">用邀请连接共享站</button>
      </div>
      <p class="hint" v-else-if="state.user.offline">已用本机离线口令打开，可查阅有效的好友离线副本。共享和授权操作暂停。</p>
      <p class="notice" v-if="state.user.primary">正在使用原来的本机仓库。退出后仍能查料和出入库，重新登录时会同步已授权的内容。</p>
      <div v-else class="notice">
       个人库存、项目和账本保存在这台电脑。退出登录可回到游客仓库，登录原账号可回到原仓库。
       <template v-if="state.user.remote">旧本机账号请选「仅本机」。{{state.user.offline?"连接共享站并登录后才能从旧本机账号复制。":""}}</template>
       共享箱物料请在原仓库取回。
       <button class="link" :disabled="busy" @click="migration">预览迁移 →</button>
      </div>
      <p v-if="state.user.remembered&&!state.user.offline" class="hint">已保持登录。直接关闭窗口即可，主动退出会取消自动登录。</p>
      <div v-if="state.user.remote" class="stack local-access">
        <div class="row-title"><b>本机离线访问</b><span class="tag" :class="{green:enabled}">{{enabled?"已启用":"未启用"}}</span></div>
        <p class="hint">设置独立口令后，好友服务关机时也能在此仓库工作。仅用于本机访问，Excel 文件仍以原格式保存。</p>
        <div v-if="!editKey" class="actions">
          <button class="link" @click="editKey=true">{{enabled?"修改离线口令":"设置离线口令"}}</button>
          <button v-if="enabled" class="link" :disabled="busy" @click="localAccess(true)">关闭离线访问</button>
        </div>
        <form v-else @submit.prevent="localAccess()" class="stack">
          <label>本机离线口令<input type="password" autocomplete="new-password" placeholder="至少 8 位，建议与账号密码不同" v-model="pass" required minlength="8" maxlength="128"></label>
          <label>再输入一次<input type="password" autocomplete="new-password" v-model="again" required minlength="8" maxlength="128"></label>
          <small>启用后，登录页会在此设备列出账号名和服务地址。</small>
          <div class="actions"><button class="btn btn-sm" type="button" :disabled="busy" @click="editKey=false;pass='';again='';error=''">取消</button><button class="btn btn-sm btn-blue" :disabled="busy">保存口令</button></div>
        </form>
      </div>
      <p v-if="error" class="bad">{{error}}</p>
      <div class="modal-actions"><button class="btn" @click="close">关闭</button><button class="btn btn-danger" :disabled="busy" @click="logout">退出登录</button></div>
    </template>
    <form v-else @submit.prevent="login" class="stack">
      <div v-if="!switching" class="mode-seg auth-modes">
        <button type="button" v-if="state.device?.server" :disabled="busy" :class="{active:personal}" @click="mode('personal')">我的服务器</button>
        <button type="button" :disabled="busy" :class="{active:remote&&!personal}" @click="mode('remote')">{{state.device?.server?"其他服务":"连接好友服务"}}</button>
        <button type="button" :disabled="busy" :class="{active:!remote&&!device}" @click="mode('guest')">仅本机</button>
        <button type="button" v-if="localProfiles.length" :disabled="busy" :class="{active:device}" @click="mode('local')">离线仓库</button>
      </div>
      <template v-if="device">
        <p class="hint">离线打开这台电脑的个人仓库。退出后重新连接好友服务即可处理共享申请。</p>
        <label>本机仓库<select v-model="pid" required><option v-for="x of localProfiles" :value="x.id" :key="x.id">{{x.handle}} · {{x.server}}</option></select></label>
        <label>本机离线口令<input type="password" v-model="pass" required minlength="8" maxlength="128" autocomplete="off"></label>
      </template>
      <template v-else>
      <div class="site-ready" v-if="personal">
        <b>{{enroll?'这台电脑已完成配对':'我的好友服务'}}</b>
        <small>{{state.device.server}}</small>
        <p>{{enroll?'设置账号和密码即可开通。原来的库存、项目与账本均留在本机，尚未授权的好友看不到库存。':'站主登录后直接使用原仓库，好友可凭你的邀请用浏览器注册。'}}</p>
        <template v-if="state.device.setup&&DESKTOP">
          <small>{{state.device.cloud?.offline?'私有同步暂不可用':state.device.cloud?.enabled?'已私有同步 '+state.device.cloud.count+' 种 · 可用 '+state.device.cloud.quantity+' 件':'私有云库存未开启'}}</small>
          <button type="button" class="link" :disabled="busy" @click="togglePaired">{{state.device.cloud?.enabled?'停止私有同步':'开启私有同步'}}</button>
        </template>
      </div>
      <p v-else-if="remote" class="hint">{{reg?"粘贴好友发来的完整邀请链接。共享站注册成功后会自动发出好友申请。":"已在网页注册？直接用共享站账号登录。新朋友可将邀请链接粘贴到服务地址。"}}</p>
      <div v-else class="site-ready"><b>只在当前电脑使用</b><p>本机账号不能跨电脑添加好友。收到邀请请选「连接好友服务」。</p></div>
      <label v-if="remote&&!personal">服务地址<input v-model.trim="form.server" required @input="changeServer" @paste="pasteInvite" placeholder="粘贴网页邀请链接、HTTPS 地址或局域网邀请" autocomplete="off" spellcheck="false"></label>
      <label v-if="remote && reg && !enroll">注册邀请码<input v-model.trim="form.invite" @paste="pasteInvite" placeholder="可直接粘贴完整邀请链接" required autocomplete="off" spellcheck="false"></label>
      <label>账号<input v-model.trim="form.handle" required maxlength="32" placeholder="3–32 位英文、数字或下划线" autocomplete="username"></label>
      <label v-if="reg">昵称<input v-model.trim="form.display" maxlength="32" placeholder="好友看到的名字（可选）"></label>
      <label>密码<input v-model="form.password" type="password" minlength="8" maxlength="128" required placeholder="至少 8 位" :autocomplete="reg?'new-password':'current-password'"></label>
      </template>
      <div v-if="canRemember" class="remember-device">
       <label class="inline"><input type="checkbox" v-model="remember" @change="changeRemember" :disabled="busy"> 在这台电脑保持登录 30 天</label>
       <small>{{remember?'重开自动回到本账号，公用电脑请取消勾选。':'仅本次登录，关闭软件后不再自动连接。'}}</small>
      </div>
      <button type="button" v-if="state.device?.saved&&remote" class="link" @click="forget" :disabled="busy">取消已保存的自动登录</button>
      <p v-if="!personal&&!device" class="hint">{{switching?"本机库存会保留。登录成功后切换到共享站账号的独立仓库。":"登录后使用独立仓库，未提交的表单会清空。原库存留在原处。"}}</p>
      <p v-if="error" class="bad" role="alert">{{error}}</p>
      <button class="btn btn-blue" type="submit" :disabled="busy">{{busy?"正在连接…":device?"离线打开":enroll?"开通并使用原仓库":reg?"注册并登录":"登录"}}</button>
      <button type="button" v-if="!device" class="link" :disabled="busy" @click="reg=!reg; error=''">{{reg?"已有账号，返回登录":personal&&state.device?.setup?"首次使用，开通站主账号":"没有账号？注册账号"}}</button>
    </form>
  </Modal>
</template>
<style scoped>
.site-name { overflow-wrap: anywhere; }
</style>
