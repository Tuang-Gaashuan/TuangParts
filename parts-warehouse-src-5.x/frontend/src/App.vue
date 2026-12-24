<script setup>
import {onMounted,onBeforeUnmount,ref,watch,computed,nextTick} from "vue";
import {state,go,uiGet,uiSet,answer,needLogin} from "./state.js";
import { navigation as NAV, visit } from "./state/navigation.js"
import { usePageView } from "./shell/usePageView.js"
import { useWarehouse } from "./shell/useWarehouse.js"
import { actionsCount } from "./services/sharing.js"
import {version} from "../package.json";
import {startUpdateChecks, stopUpdateChecks, updateState} from "./appUpdater.js";
import QuickSearch from "./components/QuickSearch.vue";
import SharedPart from "./components/SharedPart.vue";
import { openMarket } from "./market.js"
import { PAGES } from "./shell/pages.js"
import RecentOps from "./components/RecentOps.vue";
import Settings from "./components/Settings.vue";
import Account from "./components/Account.vue";
import Modal, {topDialog, trapTab} from "./components/Modal.vue";
const {opening,reconnecting,restoreError,tryAgain,chooseAnother,loadSettings} = useWarehouse()
const collapsed=ref(uiGet("sidebar_collapsed")==="1"), width=ref(Number(uiGet("sidebar_width"))||190), resizing=ref(false);
const input=ref(), mobile=ref(false), rail=ref(), menu=ref();
const {pageView,topName} = usePageView(mobile)
const drawerMoved=ref(false);
const compactScreen=window.matchMedia("(max-width: 880px)");
const narrow=ref(compactScreen.matches);
let endResize;
function screenChanged(){
 narrow.value=compactScreen.matches;
 drawerMoved.value=false;
 endResize?.();
 if(!narrow.value)mobile.value=false;
 else if(rail.value?.contains(document.activeElement))menu.value?.focus();
}
watch(mobile,async open=>{
 await nextTick();
 if(topDialog.value||open!==mobile.value)return;
 if(open){
  const active=rail.value?.querySelector('[aria-current="page"]') || rail.value?.querySelector(".logo");
  active?.focus();
 }
 else if(narrow.value&&!document.activeElement?.closest(".omnibox"))menu.value?.focus({preventScroll:true});
});
const count=computed(()=>actionsCount());
const connection=computed(()=>{
 if(state.resuming||state.inbox?.warming)return "正在连接";
 if(!state.user&&reconnecting.value)return "等待重连";
 if(!state.user)return state.device?.setup?"开通共享站":"连接共享站";
 if(!state.user.remote)return "仅本机 · 连接共享站";
 if(state.user.offline)return "离线仓库";
 if(state.inbox?.offline||state.socialFailed)return "共享站离线";
 return state.inbox?.at?"共享站已连接":"正在连接";
});
function openConnection(){
 if(state.user?.remote)nav("friends");
 else needLogin("friends",!!state.user);
}
const badges=computed(()=>({market:state.marketCount,lowstock:state.lowCount,purchase:state.cart.length,friends:count.value}));
function toggle(){
 if(narrow.value){drawerMoved.value=true;mobile.value=!mobile.value;return}
 collapsed.value=!collapsed.value;
 uiSet("sidebar_collapsed",collapsed.value?"1":"0");
}
function resize(e){
 if(collapsed.value||narrow.value||e.button!==0)return;
 endResize?.();
 resizing.value=true;
 const move=ev=>width.value=Math.max(187,Math.min(300,ev.clientX));
 endResize=()=>{
  window.removeEventListener("pointermove",move);
  for(const name of ["pointerup","pointercancel","blur"])window.removeEventListener(name,endResize);
  endResize=null;
  resizing.value=false;
  uiSet("sidebar_width",width.value);
 };
 window.addEventListener("pointermove",move);
 for(const name of ["pointerup","pointercancel","blur"])window.addEventListener(name,endResize);
 e.preventDefault();
}
function railKey(e){
 if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.altKey||e.metaKey)return;
 if(e.target.matches(".rail-drag")){
  const delta={ArrowLeft:-8,ArrowRight:8,Home:-300,End:300}[e.key];
  if(!delta)return;
  e.preventDefault();
  width.value=Math.max(187,Math.min(300,width.value+delta));
  uiSet("sidebar_width",width.value);
  return;
 }
 const items=[...rail.value.querySelectorAll("nav button")], index=items.indexOf(e.target);
 if(index<0)return;
 const next={ArrowUp:index-1,ArrowDown:index+1,Home:0,End:items.length-1}[e.key];
 if(next===undefined)return;
 e.preventDefault();
 items[(next+items.length)%items.length].focus();
}
function nav(page){
 mobile.value=false;
 visit(page);
}
function alerts(){
 const other=state.inbox?.friends?.some(f=>f.state==="pending"&&f.created_by!==state.user?.id);
 go("friends",{friendsTab:other?"contacts":state.inbox?.pending?.length?"mine":"loans",borrowBinding:null,borrowItem:null});
}

function dismissNotice(){
 if(state.toast?.kind==="info")state.toast=null;
}
function key(e){
 if(opening.value||e.isComposing||e.keyCode===229||e.defaultPrevented)return;
 if(mobile.value&&!topDialog.value){
  if(e.key==="Escape"){e.preventDefault();mobile.value=false}
  if(e.key==="Tab")trapTab(e,rail.value);
 }
 if(!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey)return;
 const k=e.key.toLowerCase();
 if(k!=="k"&&k!==",")return;
 e.preventDefault();
 if(topDialog.value||e.repeat)return;
 mobile.value=false;
 if(k===",")state.settingsOpen=true;
 else nextTick(()=>input.value?.focus());
}
function marketJump(){openMarket(state.marketNotice?.tab||"matches")}
function warn(e){if(state.cartDirty){e.preventDefault();e.returnValue=""}}

onMounted(()=>{
 startUpdateChecks();
 document.addEventListener("pointerdown",dismissNotice,true);
 document.addEventListener("keydown",dismissNotice,true);
 compactScreen.addEventListener("change",screenChanged);
 window.addEventListener("tp-market-open",marketJump);
 window.addEventListener("tp-share-open",alerts);
 window.addEventListener("keydown",key);
 window.addEventListener("beforeunload",warn);
});
onBeforeUnmount(()=>{
 stopUpdateChecks();
 document.removeEventListener("pointerdown",dismissNotice,true);
 document.removeEventListener("keydown",dismissNotice,true);
 compactScreen.removeEventListener("change",screenChanged);
 window.removeEventListener("tp-market-open",marketJump);
 window.removeEventListener("tp-share-open",alerts);
 window.removeEventListener("keydown",key);
 window.removeEventListener("beforeunload",warn);
 endResize?.();
});
</script>
<template>
  <div v-if="opening" class="restore-screen">
    <section v-if="state.device?.saved" class="restore-box" role="status">
      <b>TuangParts</b>
      <h2>{{reconnecting?"正在等待共享站":"正在打开个人仓库"}}</h2>
      <p v-if="reconnecting">{{restoreError}}。登录状态已保留，联网后会自动重试。</p>
      <div class="actions" v-if="reconnecting">
        <button class="btn btn-blue" @click="tryAgain" :disabled="state.resuming">{{state.resuming?"连接中…":"立即重试"}}</button>
        <button class="btn" @click="chooseAnother(true)" :disabled="state.resuming">其他登录方式</button>
        <button class="link" @click="chooseAnother(false)" :disabled="state.resuming">暂用本机仓库</button>
      </div>
    </section>
  </div>
  <div v-else class="desk" :inert="!!topDialog" :style="{'--rail-size':(collapsed?68:width)+'px'}"
    :class="{compact:collapsed,'mobile-open':mobile,'drawer-moved':drawerMoved,resizing}">
    <button class="shade" type="button" aria-label="收起导航" tabindex="-1" :inert="!mobile" @click="mobile=false"></button>
    <aside ref="rail" id="workspace-nav" class="rail" aria-label="工作区导航" :inert="narrow&&!mobile"
      :role="mobile?'dialog':undefined" :aria-modal="mobile||undefined" @keydown="railKey">
      <button class="logo" @click="nav('home')" title="TuangParts 工作台">
        <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true"><rect width="32" height="32" rx="9" fill="currentColor"/><g stroke="var(--on-accent)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 9h18M16 9v15M8 15h3v5m13-5h-3v5"/><circle cx="11" cy="22" r="1"/><circle cx="21" cy="22" r="1"/></g></svg>
        <strong>TuangParts</strong>
      </button>
      <button v-if="narrow" type="button" class="drawer-close" aria-label="关闭导航" @click="mobile=false">
        <svg class="ic" aria-hidden="true"><use href="#i-x"/></svg>
      </button>
      <div class="nav-body">
        <nav v-for="[name,items] in NAV" :key="name">
          <small>{{name}}</small>
          <button v-for="[id,label,icon] in items" :key="id" :title="label" :aria-label="label" :aria-current="state.page===id?'page':undefined" :class="{chosen:state.page===id}" @click="nav(id)">
            <svg class="ic" :class="{'workspace-icon':id==='home'}" aria-hidden="true"><use :href="'#i-'+icon"/></svg><span>{{label}}</span><em v-if="badges[id]" :class="{shortage:id==='lowstock'}">{{badges[id]}}</em>
          </button>
        </nav>
      </div>
      <nav class="nav-end">
        <button aria-label="最近操作" title="最近操作" @click="state.recentOpen=true;mobile=false"><svg class="ic"><use href="#i-undo"/></svg><span>最近操作</span></button>
        <button aria-label="设置" :title="updateState.available?'有新版本，查看更新':'设置 (Ctrl + ,)'" aria-keyshortcuts="Control+, Meta+,"
          :class="{'update-ready':updateState.available}" :aria-description="updateState.available?'有新版本可用':undefined"
          @click="state.settingsTab=updateState.available?'about':'path';state.settingsOpen=true;mobile=false"><svg class="ic"><use href="#i-sliders"/></svg><span>设置</span><small>{{version}}</small></button>
      </nav>
      <div class="rail-drag" @pointerdown="resize" title="拖动或用左右方向键调整导航宽度" tabindex="0" role="separator"
        aria-label="导航宽度" aria-orientation="vertical" aria-valuemin="187" aria-valuemax="300" :aria-valuenow="width"></div>
    </aside>
    <div class="workspace" :inert="mobile">
      <header class="bar">
        <button ref="menu" class="iconbtn" type="button" @click="toggle" aria-label="切换导航"
          aria-controls="workspace-nav" :aria-expanded="narrow?mobile:!collapsed"><svg class="ic"><use href="#i-menu"/></svg></button>
        <span class="crumb">{{topName}}</span>
        <QuickSearch ref="input"/>
        <span class="spacer"></span>
        <button v-if="state.device?.server||state.device?.suggested||state.user" :disabled="state.resuming" class="connection" :title="state.inbox?.server||state.device?.server||state.device?.suggested||'仅在本机使用'" @click="openConnection"><i :class="{online:state.inbox?.at&&state.user?.remote&&!state.user.offline&&!state.inbox.offline}"></i>{{connection}}</button>
        <button v-if="state.user" class="iconbtn bell" title="共享通知" @click="alerts"><svg class="ic"><use href="#i-bell"/></svg><em v-if="count">{{count}}</em></button>
        <button class="account" :disabled="state.resuming" :aria-label="state.user?'我的账号':'登录 / 注册'" @click="needLogin('home')"><span class="avatar">{{state.user?.display?.[0]||"客"}}</span><span>{{state.user?.display||"登录 / 注册"}}</span><svg class="ic ic-sm"><use href="#i-chevron-down"/></svg></button>
      </header>
      <main class="page" ref="pageView" :key="state.profileVersion" :aria-label="topName">
        <KeepAlive :exclude="['Search']"><component :is="PAGES[state.page]" :key="state.page"/></KeepAlive>
      </main>
    </div>
  </div>
  <div v-if="state.marketNotice&&state.page!=='market'&&!state.authOpen" class="deal-alert" role="status" :inert="mobile||!!topDialog">
    <button @click="marketJump"><svg class="ic"><use href="#i-ticket"/></svg><span><b>立创领券</b><small>{{state.marketNotice.message}}</small></span><span>→</span></button>
    <button class="iconbtn" aria-label="收起优惠提醒" @click="state.marketNotice=null"><svg class="ic"><use href="#i-x"/></svg></button>
  </div>
  <RecentOps v-if="state.recentOpen" @close="state.recentOpen=false"/>
  <Settings v-if="state.settingsOpen" @close="state.settingsOpen=false" @saved="loadSettings"/>
  <Account v-if="state.authOpen"/>
  <SharedPart v-if="state.sharedOffer" :key="state.sharedOffer.owner+state.sharedOffer.id"/>
  <Modal v-if="state.confirm" @close="answer(false)">
    <h3>请确认</h3><p class="hint confirm-text">{{state.confirm.text}}</p>
    <div class="modal-actions"><button class="btn btn-ghost" data-initial-focus @click="answer(false)">取消</button>
      <button class="btn" :class="state.confirm.danger?'btn-danger':'btn-blue'" @click="answer(true)">{{state.confirm.okText}}</button></div>
  </Modal>
  <Transition name="toast-fade">
    <div v-if="state.toast" class="toast show" :class="{'toast-error':state.toast.kind==='error'}"
      role="status" aria-live="polite">{{state.toast.text}}</div>
  </Transition>
</template>
