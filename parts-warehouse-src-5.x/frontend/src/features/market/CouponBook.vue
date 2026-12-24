<script setup>
import { center, money, shortMoney } from "../../market.js"
import { number, stamp } from "../../flows.js"
import { go } from "../../state.js"
import Modal from "../../components/Modal.vue"
import { useCouponList } from "./useCouponList.js"

const props = defineProps({
  board: {type:Object, required:true}, quote:Object, busy:Boolean, sourceLabel:String,
  hasCoded:Boolean, save:{type:Function, required:true}
})
const emit = defineEmits(["refresh", "turnPage"])
const { q, tab, page, per, filter, focus, qualKey, qual, options, availableLines,
  groups, current, shortcuts, results, items, choose, mark, matchingLabel, verdict, losesShipping } = useCouponList(props)
const labels={public:"公开券",held:"已领",used:"已用",ignore:"已忽略"}
const sourceLabels={website:"官网核对",paste:"粘贴核对",archive:"券包表核对"}
function expiry(c){
 return c.end.slice(5,7)+" 月 "+c.end.slice(8,10)+" 日 "+c.end.slice(11,16)+" 截止"
}
defineExpose({clearFocus: () => { focus.value = "" }})
</script>

<template>
  <div class="coupon-book" :aria-busy="busy">
   <div class="market-tabs" role="group" aria-label="优惠券筛选">
    <button v-for="t in groups" :key="t.id" @click="choose(t.id)" :aria-pressed="t.id===tab">{{t.title}} <em>{{number(t.items.length)}}</em></button>
   </div>
   <div class="deal-find">
     <label><svg class="ic"><use href="#i-search"/></svg><input v-model="q" type="search" aria-label="查找品牌券" placeholder="搜品牌、券号或关联物料"></label>
     <button class="btn btn-sm" :aria-pressed="filter==='watch'" @click="filter=filter==='watch'?'all':'watch'">{{filter==='watch'?"✓ ":""}}只看关注 {{board.prefs.watched.length||""}}</button>
   </div>
   <div v-if="shortcuts.length" class="coupon-shortcuts" role="group" aria-label="按本单试算或有效期筛选">
     <button v-for="s in shortcuts" :key="s.id" :aria-pressed="focus===s.id" :class="{warn:s.id==='expiry'}" @click="choose('matches',focus===s.id?'':s.id)">{{s.label}} <b>{{s.count}}</b></button>
   </div>
   <div class="search-status actions" v-if="q||filter!=='all'||focus">
     <span role="status">筛出 {{results.length}} / {{current.length}} 张券</span>
     <button class="link" @click="choose(tab)">清除筛选</button>
   </div>
   <p class="deal-caption" v-if="tab==='matches'&&quote">{{sourceLabel}} · 按折后券前小计核算。公开券逐张比较，节省金额不能相加。</p>
   <p class="deal-caption" v-else-if="tab==='matches'">按采购、缺料和关注品牌匹配。确认料号后，可查看本单差额和抵扣。</p>
   <p class="deal-caption" v-else-if="tab==='bargains'">满减门槛扣去面额后不超过 5 元，且面额至少占门槛的 60%。</p>
   <p class="deal-caption" v-else-if="tab==='held'">核对时间以券面记录为准，手动标记仅在本机保存。结算后请标为已用。</p>
   <p class="deal-caption" v-else-if="tab==='archive'">只显示仍在有效期内的记录。恢复后需重新确认持券。</p>
   <p class="deal-caption" v-else>有效期按北京时间计算。公开活动的领取资格与剩余名额以商城为准。</p>
   <article v-for="c in items" :key="c.key" class="voucher" :class="{owned:c.mark==='held',restricted:c.blocked||['used','ignore'].includes(c.mark)}">
    <button class="value-stub" @click="qualKey=c.key" :aria-label="c.name+' 条件 · 满 '+shortMoney(c.threshold)+' 减 '+shortMoney(c.amount)">
     <strong :class="{long:shortMoney(c.amount).length>5}">{{shortMoney(c.amount)}}</strong>
     <span v-if="c.threshold">满 {{shortMoney(c.threshold)}} <span>可用</span></span>
     <span v-else>无金额门槛</span>
    </button>
    <div class="deal-mid">
     <div class="deal-heading"><button class="deal-brand" :title="c.brand+' · '+c.name" @click="qualKey=c.key">{{c.brand}}</button>
      <button class="star-brand" :disabled="busy" :title="c.watched?'取消关注':'关注品牌'" :aria-label="(c.watched?'取消关注':'关注')+c.brand" :aria-pressed="c.watched" @click="save({key:c.key,watch:!c.watched})">{{c.watched?"★":"☆"}}</button>
      <span class="deal-status" :class="{good:c.mark==='held'}">{{c.mark==='held'?'✓ ':''}}{{labels[c.mark]}}</span>
     </div>
     <button v-if="!c.offer||c.offer.status==='stale'" class="deal-tie" :class="{warn:c.blocked||c.condition&&c.mark==='public'}" @click="qualKey=c.key" :title="verdict(c)">{{verdict(c)}}</button>
     <button v-else-if="c.matches.length" class="deal-tie with-offer" @click="qualKey=c.key" :title="matchingLabel(c)">{{matchingLabel(c)}}</button>
     <small class="deal-expiry" :class="{warn:c.expiring}" :title="stamp(c.end)+' 截止（北京时间）'">{{expiry(c)}}<span v-if="c.expiring"> · 即将到期</span></small>
     <small v-if="sourceLabels[c.markSource]" class="deal-source">{{sourceLabels[c.markSource]}} · {{stamp(c.markAt)}}</small>
     <button v-if="c.offer&&c.offer.status!=='stale'" class="coupon-impact" @click="qualKey=c.key" :title="verdict(c)" :class="{good:c.rank<=1,warn:c.rank===2}">
      <strong>{{verdict(c)}}</strong>
      <small>计券 {{money(c.offer.subtotalCents)}}<span v-if="c.offer.marginCents>0"> · 超出 {{money(c.offer.marginCents)}}</span></small>
      <small v-if="!c.offer.gapCents&&c.offer.simulatedGapCents" class="warn">再降 {{quote.dropPercent}}% 将差 {{money(c.offer.simulatedGapCents)}}</small>
      <small v-if="losesShipping(c.offer)" class="warn">用券后低于 {{money(quote.shippingThresholdCents)}}，需比较运费</small>
     </button>
    </div>
    <div class="deal-controls">
     <template v-if="c.mark==='held'"><button class="btn btn-sm" :disabled="busy" @click="mark(c,'used')">标为已用</button><button class="link minor-action" :disabled="busy" @click="mark(c,'public')">撤销已领</button></template>
     <template v-else-if="c.mark==='public'"><button v-if="!c.blocked" class="btn btn-sm" :disabled="board.stale||busy" @click="mark(c,'held')">标为已领</button><button class="link minor-action" :disabled="busy" @click="mark(c,'ignore')">忽略</button></template>
     <button v-else class="link" :disabled="busy" @click="mark(c,'public')">恢复</button>
    </div>
   </article>
   <div v-if="!items.length" class="market-empty">
    <svg class="ic"><use href="#i-ticket"/></svg>
    <b>{{!board.fetchedAt?"还没有公开活动记录":q||filter==='watch'||focus?"没有符合条件的券":tab==="held"?"暂无已领券":tab==="matches"?"当前没有匹配的品牌券":"这里暂时没有券"}}</b>
    <button v-if="!board.fetchedAt" class="link" @click="emit('refresh')" :disabled="busy">读取立创公开活动</button>
    <button v-else-if="tab!=='all'" class="link" @click="choose('all','',q)">{{q?'到全部品牌券中搜索':'浏览全部品牌券'}} →</button>
    <button v-else-if="!board.coupons.length" class="link" @click="emit('refresh')" :disabled="busy">刷新有效活动</button>
   </div>
   <div v-if="results.length>per" class="actions deal-nav"><small>{{page}} / {{Math.ceil(results.length/per)}} 页</small><button class="btn btn-sm" :disabled="page===1" @click="page--; emit('turnPage')">上一页</button><button class="btn btn-sm" :disabled="page*per>=results.length" @click="page++; emit('turnPage')">下一页</button></div>
  </div>
  <Modal v-if="qual" @close="qualKey=null">
    <h3>{{qual.name}}</h3><p>{{qual.brand}} · 满 {{shortMoney(qual.threshold)}} 减 {{shortMoney(qual.amount)}}</p>
    <p class="hint">{{stamp(qual.start)}} 至 {{stamp(qual.end)}}（北京时间）</p>
    <p>{{qual.categories.join('、')||'品牌商品'}} · {{qual.blocked||qual.condition||'以商城结算条件为准'}}</p>
    <p class="hint">券号 {{qual.id}} · {{labels[qual.mark]}}<template v-if="sourceLabels[qual.markSource]"> · {{sourceLabels[qual.markSource]}} {{stamp(qual.markAt)}}（北京时间）</template><template v-else-if="qual.mark!=='public'"> · 本机标记</template>。资格和名额请在商城核实。</p>
    <section v-if="availableLines.length" class="threshold-check">
      <b>{{verdict(qual)}}</b>
      <div v-if="qual.threshold" class="margin-meter"><i :class="{miss:qual.offer.gapCents}" :style="{width:Math.min(100,qual.offer.subtotalCents*100/qual.threshold)+'%'}"></i></div>
      <p>{{sourceLabel}} · 计券 {{money(qual.offer.subtotalCents)}}</p>
      <p v-if="qual.offer.status==='available'"><template v-if="qual.offer.replacesKey">替换「{{options.get(qual.offer.replacesKey)?.name}}」后，</template>本单预计 {{money(quote.payCents-qual.offer.extraSavingCents)}}，未计运费。</p>
      <p v-if="losesShipping(qual.offer)" class="warn">用券后低于 {{money(quote.shippingThresholdCents)}}，请核对免邮资格。</p>
      <div class="plan-entry" v-for="line in availableLines" :key="line.code">
        <span>{{line.code}} × {{number(line.actual)}} · {{line.entered?"券前小计":"历史报价"}}</span><b>{{money(line.amountCents)}}</b>
      </div>
    </section>
    <template v-if="qual.matches.length">
     <p class="hint">同品牌的采购清单和未列缺口。各批需求单独核对，数量不能直接相加。</p>
     <div v-for="(m,i) in qual.matches" :key="i" class="plan-entry">{{m.name}} × {{m.qty}} <small>{{m.label}}{{m.review?" · 待核对":""}}</small></div>
    </template>
    <div v-if="qual.matches.some(m=>m.source!=='cart')" class="actions"><button class="link" @click="go('assistant');qualKey=null">核对这些需求 →</button></div>
    <div class="modal-actions"><button class="btn" @click="qualKey=null">关闭</button><button class="btn" v-if="qual.mark==='held'" :disabled="busy" @click="mark(qual,'public')">撤销已领</button><button v-else-if="qual.mark==='public'&&!qual.blocked" class="btn" :disabled="busy||board.stale" @click="mark(qual,'held')">标为已领</button><button class="btn btn-blue" @click="center">打开领券中心</button></div>
  </Modal>
</template>
