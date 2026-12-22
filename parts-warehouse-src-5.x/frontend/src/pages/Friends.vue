<script setup>
import {computed,ref,onActivated,watch} from "vue";
import {state,go,toast,ask,needLogin,changed} from "../state.js";
import {DESKTOP,get} from "../api.js";
import {social,loadSocial,partText,quantity,grantNames,localTime} from "../flows.js";
import {friendCode} from "../friendCodes.js";
import {partFilter} from "../partSearch.js";
import ShareForm from "../components/ShareForm.vue";
import PickupFeed from "../components/PickupFeed.vue";
import CloudStock from "../components/CloudStock.vue";
import {shareStates as labels,finished as done,modeName,terms,shareActions as words,shareMessage,availableActions,needsAttention} from "../shareTerms.js";
import Grant from "../components/Grant.vue";
import Invites from "../components/Invites.vue";
import Chip from "../components/Chip.vue";
import Modal from "../components/Modal.vue";
const grant=ref(null),direct=ref(null),limit=ref(60);
const data=computed(()=>state.inbox), me=computed(()=>state.user?.id);
const error=computed(()=>data.value?.offline||state.socialFailed);
const localOnly=computed(()=>!!state.user&&!state.user.remote);
const friendError=ref(""),recordFilter=ref("all"),recordSearch=ref("");
const locationText=computed(()=>{
 if(localOnly.value)return "仅本机 · 未连接共享站";
 if(state.user?.offline)return "离线仓库 · 只读共享记录";
 return (data.value?.server||"共享站")+" · "+(error.value?"离线":stamp.value?"上次刷新 "+stamp.value:"正在连接")
});
const busy=ref(false),code=ref(""),borrow=ref(null),stock=ref([]),stockQ=ref(""),selected=ref(null),publishing=ref(false);
const contact=ref(""),history=ref(false),searched=ref(false),inviteOpen=ref(false);
const stamp=computed(()=>data.value?.at&&!data.value?.offline?new Date(data.value.at).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"}):"");
const backLabels={assistant:"返回备料",outbound:"返回核料",purchase:"返回采购",lowstock:"返回补货"};
const friends=computed(()=>data.value?.friends.filter(f=>f.state==="friends")||[]);
const incoming=computed(()=>data.value?.friends.filter(f=>f.state==="pending"&&f.created_by!==me.value).length||0);
const mine=computed(()=>data.value?.offers.filter(o=>o.owner===me.value)||[]);
const offers=computed(()=>{
 const filter=partFilter(state.friendsQuery);
 const automatic=state.borrowItem&&state.friendsQuery===state.borrowItem.name;
 return (data.value?.offers||[]).filter(o=>o.owner!==me.value && (!contact.value||o.owner===contact.value)&&
   ((automatic&&o.fit?.rank<3)||filter(o)))
   .sort((a,b)=>(a.fit?.rank??3)-(b.fit?.rank??3));
});
const tabs=computed(()=>[["find","找物料",0],["loans","共享记录",actionable.value],["mine","我的共享箱",data.value?.pending.length||0],["contacts","好友",incoming.value],["cloud","我的云库存",0]]);
const records=computed(()=>data.value?.loans.filter(l=>history.value===done(l))||[]);
const loans=computed(()=>records.value.filter(l=>{
 const q=recordSearch.value.trim().toLowerCase();
 if(recordFilter.value==="mine"&&l.owner!==me.value)return false;
 if(recordFilter.value==="received"&&l.owner===me.value)return false;
 if(recordFilter.value==="todo"&&!needsAttention(l,me.value))return false;
 return !q||[l.name,partText(l),l.owner_name,l.borrower_name,l.owner_handle,l.borrower_handle,l.note].join(" ").toLowerCase().includes(q)
}));
function resetRecords(){recordFilter.value="all";recordSearch.value=""}
watch(history,resetRecords);
const actionable=computed(()=>data.value?.loans.filter(l=>needsAttention(l,me.value)).length||0);
const actions=l=>availableActions(l,me.value);
const view=computed(()=>error.value?"find":state.friendsTab);
const tabsShown=computed(()=>error.value?[]:tabs.value);
watch([()=>state.friendsQuery,contact],()=>limit.value=60);
watch(data,x=>{
 if(!x||x.offline){grant.value=null;direct.value=null;borrow.value=null;publishing.value=false}
 else if(borrow.value&&!x.offers.some(o=>o.id===borrow.value.o.id&&o.owner===borrow.value.o.owner&&o.available===borrow.value.o.available&&!!o.pickup===!!borrow.value.o.pickup))borrow.value=null;
 if(contact.value&&!x?.friends.some(f=>f.id===contact.value))contact.value="";
});
async function refresh(force=false){
 if(!state.user)return;
 busy.value=true;
 try{await loadSocial(true,force===true)}
 catch{ /* loadSocial 仅保留当前账号最近一次请求的结果。 */ }
 finally{busy.value=false}
}
function fromStock(){
 if(!state.shareItem||!state.user||state.user.offline||data.value?.offline)return;
 selected.value={it:state.shareItem,qty:1};stock.value=[state.shareItem];stockQ.value=state.shareItem.name;
 state.shareItem=null;publishing.value=true;
}
onActivated(()=>{fromStock();if(state.user)refresh()});
watch(()=>state.shareItem,fromStock);
watch(()=>state.borrowItem,()=>contact.value="");
async function run(action,payload,success,confirmText=""){
 if(busy.value||!me.value)return;
 if(error.value&&action!=="retry")return toast("连接恢复后请先刷新核对","error");
 if(confirmText&&!await ask(confirmText,{okText:words[action]||"确认",danger:["remove","reject","cancel"].includes(action)}))return;
 busy.value=true;
 try{
   const res=await social(action,payload,{quiet:action==="add"});
   const settled=res.state==="completed";
   if(res.credited){changed();clearSearch()}
   if(action==="pickup"||action==="apply")resetRecords()
   toast(res.message||(res.credited?"已领用 "+payload.qty+" 件，已计入本次备料":settled?"已确认收到，本次共享完成":success),res.pending||res.credited===false?"error":"info");
   if(settled)history.value=true;
   if(action==="add"){code.value="";friendError.value=""}
   if(action==="grant")grant.value=null;
   if(action==="direct"){direct.value=null;changed()}
   if(action==="apply"||action==="pickup"){borrow.value=null;state.friendsTab="loans";history.value=settled}
   if(["publish","withdraw","retry"].includes(action)){
     changed();selected.value=null;publishing.value=false;state.friendsTab="mine";
   }
   await refresh();
 }catch(e){
   if(action==="add")friendError.value=e.message;
   await refresh()
 }finally{busy.value=false}
}
function addFriend(){
 if(busy.value)return;
 friendError.value="";
 try{
   const address=friendCode(code.value);
   if(address===state.user.code.toUpperCase())throw Error("这是你自己的好友码，请填写对方的好友码。");
   return run("add",{code:address},"已发送好友申请");
 }catch(e){friendError.value=e.message}
}
async function act(l,a){
 if(a==="direct"){
   if(busy.value)return;
   busy.value=true;
   try{direct.value={l,...await social("direct_preview",{id:l.id,mode:l.mode||"loan"})}}
   catch{await refresh()}finally{busy.value=false}
   return;
 }
 const text=shareMessage(l,a);
 run(a,{id:l.id,mode:l.mode||"loan"},words[a]+"成功",words[a]+" · "+modeName(l)+" · "+l.name+" × "+l.qty+"\n"+text);
}
async function copy(){
 try{await navigator.clipboard.writeText(state.user.code);toast("已复制好友码")}
 catch{
  const input=document.getElementById("mycode");input.select();
  toast(document.execCommand("copy")?"已复制好友码":"已选中好友码，请按 Ctrl+C");
 }
}
function chooseOffer(o){
 if(!data.value?.shareModes)return toast("好友服务版本较旧，请先升级服务再发起共享。","error");
 borrow.value={o}
}
function send(action,payload){
 return run(action,payload,action==="pickup"?"已登记并通知好友":"申请已发出");
}
function toggleCloud(enabled){
 const text=enabled?"同步可用物料的型号、品牌、封装、规格、分类和数量到当前好友服务，供本人在线查看？好友权限保持不变。":"停止私有同步？已向好友开放的库存仍会按权限同步。若需停止对外共享，请在好友页暂停全部共享。";
 return run("private_stock",{enabled},enabled?"已开启私有同步":"已关闭私有同步",text);
}
let lookupId=0;
async function lookup(){
 const n=++lookupId, query=stockQ.value.trim();
 try{
   const r=await get("/api/search",{q:query});
   if(n!==lookupId||query!==stockQ.value.trim())return;
   stock.value=r.items.filter(it=>it.sub!=="未分类"&&Number(it.qty)>Number(it.held||0));
   searched.value=true;
 }catch{}
}
async function host(){
  try{await window.pywebview.api.friends_host();toast("已打开好友服务窗口，请选择监听地址")}
  catch{toast("请打开软件目录中的「启动好友服务」","error")}
}
function clearSearch(){state.friendsQuery="";state.borrowItem=null;state.borrowBinding=null;contact.value=""}
function publish(){
 const {it,qty}=selected.value;
 if(!quantity(qty)||qty>Number(it.qty)-(it.held||0))return toast("可用库存不足","error");
 run("publish",{sub:it.sub,key:it.key,qty},"已放入共享箱","将 "+it.name+" × "+qty+" 从个人可用库存转入共享箱？\n好友可按权限看见这批物料。已获免审批权限的好友可直接登记领用。");
}
function loanTime(l){return new Date(l.updated*1000).toLocaleString("zh-CN",{hour12:false})}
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
      <div v-else-if="view==='find'">
        <div v-if="state.borrowItem" class="notice notice-info">
          <b>正在查找 {{state.borrowItem.name}} × {{state.borrowItem.qty}}</b>
          <p>{{partText(state.borrowItem)}} · 已包含等值写法，结果按参数匹配程度排序。申请前请核对规格。</p>
        </div>
        <div class="actions breathing loan-filter">
          <input v-model="state.friendsQuery" type="search" class="grow" placeholder="搜型号、封装、规格或好友" aria-label="搜索好友库存">
          <select v-model="contact" aria-label="筛选好友"><option value="">全部好友</option><option v-for="f in friends" :key="f.id" :value="f.id">{{f.display}} @{{f.handle}}</option></select>
          <button class="btn" @click="clearSearch">清除筛选</button>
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
            <button v-if="!friends.length" class="link" @click="state.friendsTab='contacts'">{{localOnly?'查看本机账号':'查看好友与申请'}} →</button>
          </div>
        </div>
      </div>
      <div v-else-if="view==='contacts'" class="panels">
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
              <button class="link" @click="clearSearch();contact=f.id;state.friendsTab='find'">查看共享</button>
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
      <div v-else-if="view==='mine'" class="panel">
        <div class="row-title"><h2>我的共享箱</h2><button class="btn btn-blue btn-sm" :disabled="!!error" @click="publishing=true;stock=[];searched=false;stockQ=''">从库存转入</button></div>
        <p class="info-line">转入时从个人库存扣减。好友领用后会通知你。没有待交接或待归还的物料时，可以将剩余数量放回原库位。</p>
        <div v-for="o in mine" :key="o.id" class="line">
          <div class="spacer"><b>{{o.name}}</b><small>{{partText(o)}}</small></div>
          <span class="tag" v-if="o.direct">定向共享 · {{o.available?'待取回':'处理中'}} × {{o.total}}</span>
          <span v-else class="tag green">可用 {{o.available}} / {{o.remaining??o.total}}<template v-if="o.shared"> · 已共享 {{o.shared}}</template></span>
          <button v-if="o.local" class="btn btn-sm" :disabled="busy||o.available!==(o.remaining??o.total)||!!error||data.pending.some(p=>p.id===o.id)" @click="run('withdraw',{id:o.id},'已取回','将 '+o.name+' × '+(o.remaining??o.total)+' 放回原库位？'+(o.shared?' 已共享的 '+o.shared+' 件不计入。':''))">取回库存</button><small v-else>请从原仓库取回</small>
        </div>
        <div v-if="!mine.length" class="blank"><b>共享箱为空</b><p>从个人库存转入后，获准的好友可以直接领用，也可按权限发起申请。</p></div>
      </div>
      <div v-else class="panel record-panel">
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
    </template>
    <p v-else-if="busy" class="blank">正在读取好友与共享记录…</p>
  </template>
  <Grant v-if="grant" :person="grant" :mine="mine" :catalog="data?.catalog" :busy="busy" @close="grant=null" @save="run('grant',$event,'好友权限已更新')"/>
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
   <div class="modal-actions"><button class="btn" @click="direct=null">取消</button><button class="btn btn-blue" :disabled="busy||!!error" @click="run('direct',{id:direct.l.id,digest:direct.digest,mode:direct.mode},'已同意共享')">确认共享</button></div>
  </Modal>
  <Modal v-if="borrow" @close="!busy&&(borrow=null)">
    <ShareForm :offer="borrow.o" :binding="state.borrowItem&&borrow.o.fit?.rank===0?state.borrowBinding:null" :initial="state.borrowItem?.qty" :verify-fit="!!state.borrowItem" :busy="busy" @send="send" @close="borrow=null"/>
  </Modal>
  <Modal v-if="publishing" wide @close="publishing=false;selected=null">
    <div class="row-title"><h3>从库存转入共享箱</h3><button class="iconbtn" @click="publishing=false;selected=null">×</button></div>
    <form class="actions breathing" @submit.prevent="lookup"><input v-model="stockQ" class="grow" required placeholder="输入型号、规格或库位"><button class="btn">查找库存</button></form>
    <div v-if="searched&&!stock.length" class="blank">未找到有可用数量的已归类库存</div>
    <div class="pick-list">
      <button v-for="it in stock" :key="it.sub+JSON.stringify(it.key)" :class="{active:selected?.it===it}" @click="selected={it,qty:1}">
        <span><b>{{it.name}}</b><small>{{partText(it)}}</small></span><span>{{it.location||it.sub}} · 可用 {{Number(it.qty)-(it.held||0)}}</span>
      </button>
    </div>
    <div v-if="selected" class="actions breathing"><b>{{selected.it.name}}</b><label class="inline">转入数量<input v-model.number="selected.qty" type="number" min="1" class="short"></label><span class="spacer"></span><button class="btn btn-blue" :disabled="busy" @click="publish">确认转入</button></div>
  </Modal>
</section>
</template>
<style scoped>
.local-account{margin:0 0 16px;gap:14px;flex-wrap:wrap;border-color:var(--accent-line);background:var(--accent-soft)}
.local-account p,.code-error{margin:6px 0 0;line-height:1.6;font-size:var(--fs-sm)}
.local-account>div{flex:1 1 280px}
.local-account p{color:var(--text-2)}
.service-location{overflow-wrap:anywhere}
</style>
