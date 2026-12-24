<script setup>
import { ref } from "vue"
import { marketState } from "../state.js"
import { DESKTOP } from "../api.js"
import { center, native } from "../market.js"
import { stamp } from "../flows.js"
import Modal from "../components/Modal.vue"
import Checkout from "../components/Checkout.vue"
import CouponSync from "../components/CouponSync.vue"
import CouponBook from "../features/market/CouponBook.vue"
import EstimateSheet from "../features/market/EstimateSheet.vue"
import { useMarketBoard } from "../features/market/useMarketBoard.js"

const wallet = ref(null), book = ref(null), prefs = ref(false)
const { board, busy, active, muted, hasCoded, failure, estimate, load, reload, save, prepareWallet } = useMarketBoard(wallet)
const { quote, checking, loading, issue, entered, sourceLabel, keepPrice, price, resetInput } = estimate

function syncCoupons() {
  marketState.couponVersion++
  estimate.invalidate()
  book.value?.clearFocus()
  // 确认同步期间若收到外部导航，等用户回到领券页后再补读。
  reload()
}
async function tray() {
  try { await native("tray"); prefs.value = false } catch {}
}
</script>

<template>
<section class="market-page">
 <div class="page-title">
  <div>
   <h1>立创领券</h1>
   <p v-if="board?.fetchedAt">公开活动更新于 {{stamp(board.fetchedAt)}}（北京时间）</p><p v-else>在本机匹配采购清单、项目缺料和补货建议。</p>
   <p v-if="wallet?.status" role="status" class="inline">个人券 · {{wallet.status}}
    <button v-if="wallet.checkAction" class="link" :disabled="busy&&!wallet.checking" @click="wallet.inspect()">{{wallet.checkAction}}</button>
   </p>
  </div>
  <div class="actions coupon-actions">
   <button class="btn" @click="prefs=true" :disabled="!board"><svg class="ic"><use href="#i-bell"/></svg>{{muted?"提醒已静音":active?"提醒设置":"开启提醒"}}</button>
   <button class="btn" @click="load('force')" :disabled="busy"><svg class="ic"><use href="#i-refresh"/></svg>{{busy?"正在更新":"刷新活动"}}</button>
   <CouponSync ref="wallet" :prepare="prepareWallet" :disabled="busy" @synced="syncCoupons"/>
   <button class="btn btn-blue" @click="center">去商城领券 <svg class="ic ic-sm"><use href="#i-external"/></svg></button>
  </div>
 </div>
 <p v-if="failure" role="alert" class="notice bad">{{failure}} <button class="link" @click="load()">重试</button></p>
 <p v-if="!board&&!failure" class="hint">正在核对优惠与本机库存…</p>
 <template v-if="board">
  <div class="notice" v-if="board.problem||board.stale&&board.fetchedAt">{{board.problem}} {{board.stale?"活动记录超过 24 小时或时间有误，已暂停抵扣和提醒。":"仍在使用上次记录。"}}</div>
  <div class="market-layout">
   <CouponBook ref="book" :board="board" :quote="quote" :busy="busy" :has-coded="hasCoded" :save="save"
     :source-label="sourceLabel" @refresh="load('force')" @turn-page="$el.scrollIntoView()"/>
   <EstimateSheet :counts="board.needs.counts" :quote="quote" :loading="loading" :issue="issue"
     :source-label="sourceLabel" :busy="busy" :entered="!!entered"
     @checkout="checking=true" @price="price" @reset="resetInput"/>
  </div>
 </template>
 <Checkout v-if="checking&&quote" :initial="quote" @apply="keepPrice" @applied="checking=false" @close="checking=false"/>
 <Modal v-if="prefs&&board" @close="prefs=false">
  <h3>领券提醒</h3>
  <p class="hint">运行时每 6 小时检查一次公开活动，返回前台时会补查。相同的券只提醒一次，已领券到期前 48 小时再提醒一次。</p>
  <div class="market-settings">
   <label v-for="[v,title,desc] of [['matched','只提醒相关机会','关注品牌、采购清单和缺料里值得看的券'],['digest','加上新低门槛券','合并为一条提醒，不逐张打扰'],['off','关闭自动检查','仍可以手动刷新']]" :key="v">
    <input type="radio" name="mode" :checked="board.prefs.mode===v" @change="save({mode:v})" :disabled="busy"><span>{{title}}<small>{{desc}}</small></span>
   </label>
  </div>
  <label v-if="DESKTOP" class="check"><input type="checkbox" :checked="board.prefs.desktop" :disabled="busy||!active" @change="save({desktop:$event.target.checked})"> 在后台时使用 Windows 通知</label>
  <p class="hint" v-if="muted">静音至 {{stamp(board.prefs.muteUntil)}}（北京时间）</p>
  <div v-if="active" class="actions"><button class="link" v-if="muted" @click="save({mute:0})">取消静音</button><template v-else><button class="link" @click="save({mute:1})">静音一天</button><button class="link" @click="save({mute:7})">静音七天</button></template></div>
  <p class="hint" v-if="DESKTOP">收至托盘后仍可提醒，单击托盘图标返回。退出程序后停止检查。</p>
  <div class="modal-actions"><button v-if="DESKTOP&&active" class="btn" @click="tray">收至托盘</button><button class="btn btn-blue" @click="prefs=false">完成</button></div>
 </Modal>
</section>
</template>

<style scoped>
.market-page :deep(.quote-issues) {margin-top:14px; line-height:1.6}
.market-page :deep(.quote-issues summary) {cursor:pointer; color:var(--ink)}
.market-page :deep(.quote-issues p) {margin:8px 0 0; font-size:var(--fs-xs)}
.market-page :deep(.quote-issues small) {display:block; color:var(--text-2)}
.market-page :deep(.price-actions) {display:flex; gap:8px; flex-wrap:wrap; margin-top:15px}
.market-page :deep(.price-actions .btn) {flex:1 1 auto; padding-inline:10px}
.market-page :deep(.topup-line-head) {display:flex; align-items:baseline; justify-content:space-between; gap:8px; flex-wrap:wrap}
.market-page :deep(.go-purchase) {width:100%; margin-top:8px}
</style>
