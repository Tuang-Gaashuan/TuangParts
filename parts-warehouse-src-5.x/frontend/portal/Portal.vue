<script setup>
import {computed,ref,reactive,watch,onMounted,onUnmounted} from 'vue'
import ShareForm from '../src/components/ShareForm.vue'
import PickupFeed from '../src/components/PickupFeed.vue'
import CloudStock from '../src/components/CloudStock.vue' 
import {shareStates as states,finished as ended,modeName,shareActions,shareMessage,availableActions,needsAttention,grantNames as levels} from '../src/shareTerms.js'
import Chip from '../src/components/Chip.vue'
import {partFilter} from '../src/partSearch.js'
import Invites from '../src/components/Invites.vue'
import {friendCode,parseInvite} from '../src/friendCodes.js'
const ticket = new URLSearchParams(location.hash.slice(1)).get("invite")||""
if(location.hash)history.replaceState(null,'',location.pathname)
const reg=ref(!!ticket), data=ref(null), busy=ref(false), alert=ref(''), info=ref(''), tab=ref('search')
const form=reactive({invite:ticket,handle:"",display:"",password:""})
const search=ref(""),contact=ref(""),code=ref(""),limit=ref(40),historyOn=ref(false)
const item=ref(null),question=ref(null),sheet=ref(null),updated=ref(""),showInvite=ref(false)
const names={...shareActions,accept:'通过申请',remove:'解除关系',pause:'暂停全部共享',grant:'收回权限',setPickup:'调整领用权限'}
const explain={accept:'通过后会互相开放共享箱。普通库存需要另外授权。',remove:'双方将无法查看对方库存，未同意的申请将取消。已同意的申请仍能继续交接。',pause:'立即关闭对所有好友的共享，并取消未同意的申请。已授权离线副本在到期前可能仍然可见。',grant:'对方将只能联系你，未同意的申请将取消。之前允许的离线副本最多保留 24 小时。'}
const uid=computed(()=>data.value?.user.id)
const records=computed(()=>(data.value?.loans||[]).filter(l=>ended(l)===historyOn.value))
const contacts=computed(()=>(data.value?.friends||[]).filter(f=>f.state==='friends'))
const pending=computed(()=>(data.value?.friends||[]).filter(f=>f.state==='pending'))
const incoming=computed(()=>pending.value.filter(f=>f.created_by!==uid.value).length)
const unseen=computed(()=>(data.value?.loans||[]).filter(l=>needsAttention(l,uid.value)).length)
const materials=computed(()=>{
 const filter=partFilter(search.value)
 return (data.value?.offers||[]).filter(o=>o.owner!==uid.value&&(!contact.value||contact.value===o.owner)&&filter(o))
})
const origin=location.origin
const clock=t=>new Date(t*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})
const describe=o=>[o.package,o.brand,o.spec].filter(Boolean).join(' · ')
const actions=l=>availableActions(l,uid.value,false)
watch([search,contact],()=>limit.value=40)
// 登录凭据只在本站的安全 HttpOnly Cookie 中。网页仅保存非授权性的偏好与退出标记。
const preference='tp.keep',signedOut='tp.signedOut'
function readLocal(key){try{return localStorage.getItem(key)}catch{return null}}
function writeLocal(key,value){try{if(value)localStorage.setItem(key,value);else localStorage.removeItem(key)}catch{}}
const remember=ref(readLocal(preference)!=='0'),opening=ref(!ticket),retry=ref(false)
let view='',timer,session=0,expiry,restoring=false
let revision=0, polling=false
function clear(){
 session++;revision++;view='';data.value=null;item.value=null;question.value=null;code.value='';contact.value='';search.value='';form.password='';form.invite='';form.display='';form.handle='';reg.value=false;tab.value='search';showInvite.value=false;alert.value='';info.value='';historyOn.value=false;clearTimeout(expiry);sheet.value?.close()
}
async function api(action,b={}){
 const n=session
 const c=new AbortController(),timeout=setTimeout(()=>c.abort(),16000)
 try {
  const r=await fetch('/v1/web/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-TP-Portal':'1','X-TP-View':view},
   body:JSON.stringify(b),signal:c.signal,cache:'no-store',credentials:'same-origin',redirect:'error'})
  const res=await r.json()
  if(n!==session)throw Error('账号已切换')
  if(!r.ok||!res.ok){
    if(res.expired)clear()
    throw Error(res.error||'服务暂时无法访问')
  }
  return res
 } catch(e){
  if(e instanceof TypeError||e.name==='AbortError'||e instanceof SyntaxError)throw Error('网络连接中断。提交后请先刷新记录，避免重复申请。')
  throw e
 } finally{clearTimeout(timeout)}
}
async function load(background=false){
 const serial=++revision
 const d=await api('overview')
 if(serial!==revision || (background && (busy.value||sheet.value?.open)))return
 data.value=d;updated.value=new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false})
 if(contact.value&&!d.friends.some(f=>f.id===contact.value&&f.state==='friends'))contact.value=''
}
async function doWork(fn){
 if(busy.value)return
 revision++
 busy.value=true;alert.value='';info.value=''
 try{await fn()}catch(e){alert.value=e.message}finally{busy.value=false}
}
function scheduleExpiry(at){
 clearTimeout(expiry)
 const left=at*1000-Date.now()
 if(left<=0){clear();alert.value='登录已到期，请重新登录';return}
 // 30 天超过浏览器的单次计时上限。分段计时，服务端仍在每次请求时验证有效期。
 expiry=setTimeout(()=>scheduleExpiry(at),Math.min(left,86400000))
}
async function activate(v){
 view=v.view;session++;scheduleExpiry(v.expires)
 if(!view)return
 await load()
}
async function resume(){
 if(restoring||busy.value||data.value||reg.value)return
 restoring=true;opening.value=true;retry.value=false
 const n=session
 try{
  const v=await api('identity')
  if(n!==session||!v.user)return
  if(readLocal(signedOut)===v.view){
   view=v.view
   try{await api('logout');writeLocal(signedOut,'')}catch{}finally{clear()}
   return
  }
  await activate(v)
 }catch(e){
  if(n===session||view){retry.value=true;alert.value='暂时无法连接共享站，联网后将自动重试。'}
  else alert.value=e.message
 }finally{opening.value=false;restoring=false}
}
function manual(){retry.value=false;clear()}
function login(){doWork(async()=>{
 const v=await api(reg.value?'register':'login',{handle:form.handle,password:form.password,remember_device:remember.value,...(reg.value?{invite:form.invite,display:form.display}:{})})
 writeLocal(preference,remember.value?'1':'0');writeLocal(signedOut,'')
 const wasReg=reg.value;reg.value=false;form.password='';form.invite=''
 try{await activate(v)}catch(e){
  if(view&&remember.value)retry.value=true
  else clear()
  throw e
 }
 if(wasReg){tab.value='friends';info.value='已发给邀请人一条好友申请，通过后就能查看获准的物料。'}
})}
function reload(){doWork(load)}
function logout(){doWork(async()=>{
 const previous=view
 writeLocal(signedOut,previous)
 try{await api('logout');if(readLocal(signedOut)===previous)writeLocal(signedOut,'')}
 finally{clear()}
})}
function nav(t){tab.value=t;info.value='';alert.value='';window.scrollTo(0,0)}
function chooseItem(o){alert.value='';item.value=o;sheet.value.showModal()}
function close(){sheet.value?.close();item.value=null;question.value=null;alert.value=''}
function ask(action,payload,title,row){
 alert.value=''
 question.value={action,payload,title,message:row?shareMessage(row,action):explain[action]}
 sheet.value.showModal()
}
function setPickup(f){
 const g=f.given
 const scope=g.level===3?'普通库存和共享箱':'共享箱'
 question.value={action:'setPickup',title:f.display,payload:{id:f.id,level:g.level,cache:g.cache,rev:g.rev,pickup:!g.pickup},
 message:g.pickup?'关闭后，对方不能再直接领用。已登记的记录会保留。':'允许这位好友直接领用'+scope+'的物料？登记后立即扣减可用数并提醒你。'}
 alert.value='';sheet.value.showModal()
}
function markRead(ids){doWork(async()=>{await api('read_pickups',{ids});await load()})}
function confirm(){doWork(async()=>{
 const {action,payload}=question.value
 const result=await api(action==="setPickup"?"grant":action,payload)
 close()
 if(result.state==='completed'){historyOn.value=true;info.value='已确认收到，本次共享完成。'}
 else info.value='已更新'
 await load()
})}
function send(action,payload){doWork(async()=>{
 const result=await api(action,payload)
 close();historyOn.value=result.state==='completed';nav('records')
 info.value=action==='pickup'?'已登记领用，并通知好友。':'申请已提交，可在这里跟进交接。'
 await load()
})}
function add(){doWork(async()=>{
 const input=friendCode(code.value)
 if(input===data.value.user.code.toUpperCase())throw Error('这是你自己的好友码，请填写对方的好友码。')
 await api('add',{code:input});code.value='';info.value='已发送好友申请';await load()
})}
function pasteInvitation(e){
 const raw=e.clipboardData?.getData("text")||""
 if(!/https?:\/\//i.test(raw))return
 e.preventDefault()
 try{
  const link=parseInvite(raw)
  if(link?.server!==location.origin||!link.invite)throw Error("请直接打开邀请人发来的完整注册链接。")
  form.invite=link.invite;alert.value=""
 }catch(ex){form.invite="";alert.value=ex.message}
}
async function copy(){
 try{await navigator.clipboard.writeText(data.value.user.code);info.value='已复制好友码'}catch{info.value='请长按选中并复制好友码'}
}
async function tick(){
 if(document.hidden||busy.value||polling||sheet.value?.open)return
 if(retry.value)return resume()
 if(!view||!data.value)return
 const n=session
 // 自动刷新不抢占按钮，不清除正在阅读的提示。手动提交或切换账号后旧结果作废。
 polling=true
 try{await load(true)}
 catch(e){if(n===session&&!busy.value&&!sheet.value?.open)alert.value=e.message}
 finally{polling=false}
}
function leave(){clear();opening.value=true}
function show(e){if(e.persisted)resume()}
function changedTab(e){if(view&&e.key===signedOut&&e.newValue===view)clear()}
onMounted(()=>{
 if(!ticket)resume()
 timer=setInterval(tick,8000);document.addEventListener('visibilitychange',tick)
 window.addEventListener('online',tick);window.addEventListener('pagehide',leave)
 window.addEventListener('pageshow',show);window.addEventListener('storage',changedTab)
})
onUnmounted(()=>{
 clearInterval(timer);clearTimeout(expiry);document.removeEventListener('visibilitychange',tick)
 window.removeEventListener('online',tick);window.removeEventListener('pagehide',leave)
 window.removeEventListener('pageshow',show);window.removeEventListener('storage',changedTab)
})
</script>
<template>
<main v-if="!data" class="cover">
 <div class="poster"><div class="brand"><i>TP</i> TuangParts</div>
 <Chip/><div class="caption"><h1>好友共享</h1><p>查看可用数量，登记领用。好友会收到提醒。</p></div></div>
 <div class="login"><div v-if="opening||retry" class="web-restore" role="status">
    <h2>{{opening?'正在连接共享站':'等待网络恢复'}}</h2>
    <template v-if="retry"><p>{{alert}}</p><button class="primary" @click="resume">立即重试</button><button class="plain" @click="manual">换个账号登录</button></template>
  </div><form v-else @submit.prevent="login">
  <h2>{{reg?'接受邀请':'登录共享站'}}</h2>
  <p>{{reg?'注册后自动向邀请人发送好友申请。电脑上的「仅本机」账号需在这里单独注册。':'请使用本站账号。只在电脑本机注册过？请先用邀请链接加入共享站。'}}</p>
  <label v-if="reg">注册邀请码<input v-model.trim="form.invite" @paste="pasteInvitation" required autocomplete="off" maxlength="120" placeholder="可粘贴完整邀请链接"></label>
  <label>账号<input v-model.trim="form.handle" required minlength="3" maxlength="32" autocomplete="username" autocapitalize="none" placeholder="3–32 位英文字母、数字或下划线"></label>
  <label v-if="reg">昵称<input v-model.trim="form.display" maxlength="32" placeholder="好友看到的名字，可选"></label>
  <label>密码<input v-model="form.password" type="password" required minlength="8" maxlength="128" :autocomplete="reg?'new-password':'current-password'" placeholder="至少 8 位"></label>
  <div class="keep"><label><input type="checkbox" v-model="remember" :disabled="busy">在此设备保持登录 30 天</label>
   <small>{{remember?'公用设备请取消勾选。':'仅本页有效，关闭或刷新后需重新登录。'}}</small>
  </div>
  <p role="alert" v-if="alert" class="error">{{alert}}</p>
  <button class="primary" :disabled="busy">{{busy?'连接中…':reg?'注册并登录':'登录'}}</button>
  <button type="button" class="plain" :disabled="busy" @click="reg=!reg;alert='';form.password=''">{{reg?'已有账号，返回登录':'收到邀请？注册账号'}}</button>
 </form></div>
</main>
<main v-else class="app">
 <header><div class="head"><div class="brand"><i>TP</i> 好友共享</div>
 <div class="who">{{data.user.display}}</div><button class="plain" @click="logout" :disabled="busy">退出</button></div>
 <nav>
  <button :class="{on:tab==='search'}" @click="nav('search')">找物料</button>
  <button :class="{on:tab==='records'}" @click="nav('records')">共享记录 <em v-if="unseen">{{unseen}}</em></button>
  <button :class="{on:tab==='friends'}" @click="nav('friends')">好友 <em v-if="incoming">{{incoming}}</em></button>
  <button :class="{on:tab==='mine'}" @click="nav('mine')">我的库存</button>
 </nav></header>
 <section class="content">
  <div class="line sync"><span>上次读取 {{updated}}</span><button class="plain" :disabled="busy" @click="reload">{{busy?'处理中…':'刷新'}}</button></div>
  <p role="alert" class="error" v-if="alert&&!item&&!question">{{alert}}</p>
  <p role="status" class="note" v-if="info">{{info}}</p>
  <PickupFeed :records="data.loans" :busy="busy" @read="markRead"/>
  <CloudStock v-if="tab==='mine'" :api="api" :meta="data.catalog" :busy="busy" portal/>
  <template v-if="tab==='search'">
   <div class="lookup"><input type="search" v-model="search" aria-label="搜索物料" placeholder="型号、封装、品牌，或 0.1µF 0603"><select aria-label="筛选好友" v-model="contact"><option value="">全部好友</option><option v-for="f in contacts" :value="f.id">{{f.display}} @{{f.handle}}</option></select></div>
   <div class="line subtitle"><b>{{materials.length}} 条共享物料</b><small>请按实际领用数量登记</small></div>
   <div class="list" v-if="materials.length">
    <article v-for="o in materials.slice(0,limit)" :key="o.owner+o.id">
     <div class="line"><h3>{{o.name}}</h3><strong>{{o.available==null?'有货':o.available+' 件'}}</strong></div>
     <p>{{describe(o)}}</p><div class="line base">
      <div><b>{{o.display}} <small>@{{o.handle}}</small></b><small class="stamp">{{o.kind==='stock'?'普通库存 · '+clock(o.updated)+' 同步' :o.pickup?'共享箱 · 免审批':'共享箱 · 申请后锁定数量'}}</small></div>
      <button class="primary" :disabled="busy" @click="chooseItem(o)">{{o.pickup?'直接领用':'申请共享'}}</button>
     </div>
    </article>
   </div>
   <button v-if="materials.length>limit" class="more" @click="limit+=40">加载更多</button>
   <div class="empty" v-if="!materials.length"><Chip/><h3>{{contacts.length?'没有匹配的物料':'先添加一位好友'}}</h3><p>{{contacts.length?'试试简化型号，或请好友检查开放范围。':'好友通过并开放物料后，就能在这里查找。'}}</p><button v-if="!contacts.length" @click="nav('friends')">去看好友</button><button v-else-if="search||contact" @click="search='';contact=''">清除筛选</button></div>
  </template>
  <template v-if="tab==='records'">
    <div class="line subtitle"><h2>{{historyOn?'已结束':'进行中'}} · {{records.length}}</h2><button class="plain" @click="historyOn=!historyOn">{{historyOn?'看进行中':'看已结束'}}</button></div>
    <div v-if="!records.length" class="empty"><Chip/><h3>这里暂无共享记录</h3><p>申请、交接和完成情况都可以在这里查看。</p></div>
    <div v-else class="list"><article v-for="l in records" :key="l.id">
      <div class="line"><small>{{l.owner===uid?'提供给 '+l.borrower_name+' @'+l.borrower_handle:'向 '+l.owner_name+' @'+l.owner_handle+(l.pickup?' 领用':' 申请')}}</small><strong>{{states[l.state]}}</strong></div>
      <h3>{{l.name}} × {{l.qty}} <small class="share-tag">{{l.pickup?'免审批 · ':''}}{{modeName(l)}}</small></h3><p>{{describe(l)}}</p><p v-if="l.note" class="memo">{{l.note}}</p>
      <p v-if="l.state==='asking'&&l.owner===uid" class="note">请到原电脑「好友共享 → 共享记录」核对库位并同意共享。</p>
      <div class="line base"><small>{{clock(l.updated)}}</small><div class="actions"><button :disabled="busy" v-for="a in actions(l)" :class="['receive','approve','confirm','return'].includes(a)?'primary':''" @click="ask(a,{id:l.id,mode:l.mode||'loan'},modeName(l)+' · '+l.name+' × '+l.qty,l)">{{names[a]}}</button></div></div>
    </article></div>
  </template>
  <template v-if="tab==='friends'">
   <div class="identity"><div class="line"><div><small>我的好友码</small><h3 class="serial">{{data.user.code}}</h3></div><button @click="copy">复制好友码</button></div>
    <p>好友码只在本站有效。通过邀请注册后，无需重复添加。</p>
    <form class="inline" @submit.prevent="add"><input required v-model.trim="code" :disabled="busy" aria-label="好友码" placeholder="对方的 12 位好友码" maxlength="512" autocomplete="off"><button class="primary" :disabled="busy">添加好友</button></form>
    <button class="plain" v-if="data.user.admin" @click="showInvite=!showInvite">{{showInvite?'收起邀请':'邀请新朋友注册'}}</button>
    <Invites v-if="data.user.admin&&showInvite" :api="api" :origin="origin"/>
   </div>
   <h2 class="subtitle" v-if="pending.length">好友申请</h2>
   <div class="list" v-if="pending.length"><article v-for="f in pending" :key="f.id" class="line">
    <div><b>{{f.display}}</b><small class="stamp">@{{f.handle}}</small></div>
    <div class="actions"><button v-if="f.created_by!==uid" :disabled="busy" class="primary" @click="ask('accept',{id:f.id},f.display)">通过</button>
     <button :disabled="busy" @click="ask('remove',{id:f.id},f.display)">{{f.created_by===uid?'撤回申请':'忽略'}}</button></div>
   </article></div>
   <div class="line subtitle"><h2>好友 · {{contacts.length}}</h2><button v-if="contacts.length" class="plain danger" @click="ask('pause',{},'关闭全部共享')">暂停全部共享</button></div>
   <div class="list"><article v-for="f in contacts" :key="f.id">
    <div class="line"><h3>{{f.display}} <small>@{{f.handle}}</small></h3><button class="plain" @click="contact=f.id;search='';nav('search')">看物料</button></div>
    <p>对方给我 · {{levels[f.received.level]}}{{f.received.pickup?' · 可直接领用':''}}<br>我给对方 · {{levels[f.given.level]}}{{f.given.pickup?' · 可直接领用':''}}{{f.given.cache?'，允许保存 24 小时':''}}</p>
    <div class="actions"><button v-if="[1,3].includes(f.given.level)" class="plain" :disabled="busy" @click="setPickup(f)">{{f.given.pickup?'关闭直接领用':'允许直接领用'}}</button><button v-if="f.given.level" :disabled="busy" @click="ask('grant',{id:f.id,level:0,cache:false,rev:f.given.rev},f.display)">收回权限</button><button class="plain danger" :disabled="busy" @click="ask('remove',{id:f.id},f.display)">删除好友</button></div>
   </article></div>
   <p class="foot">在桌面端的「好友共享 → 好友」调整库存开放范围。离线只读副本由提供方另外授权，本网页不保存库存。</p>
  </template>
 </section>
</main>
<dialog ref="sheet" @cancel.prevent="!busy&&close()" aria-labelledby="dialogTitle">
 <ShareForm v-if="item" :offer="item" :busy="busy" portal @send="send" @close="close">
   <p v-if="alert" class="error" role="alert">{{alert}}</p>
 </ShareForm>
 <form v-if="question" @submit.prevent="confirm">
  <h2 id="dialogTitle">{{names[question.action]}}</h2><h3>{{question.title}}</h3><p>{{question.message}}</p>
  <p v-if="alert" class="error" role="alert">{{alert}}</p>
  <div class="actions"><button type="button" :disabled="busy" @click="close">返回</button><button class="primary" :disabled="busy">确认</button></div>
 </form>
</dialog>
</template>
