<script setup>
import { computed, nextTick, ref } from "vue"
import { post, upload } from "../api.js"
import { money, shortMoney, topupRisk } from "../market.js"
import { applyTopupToCart } from "../flows.js"
import { toast } from "../state.js"
import Modal from "./Modal.vue"
import CartPlan from "./CartPlan.vue"
import CartReader from "./CartReader.vue"

const props = defineProps({ initial: { type: Object, required: true }, batch: Array, title: String, couponConflicts: Function })
const emit = defineEmits(["close", "apply", "applied"])
const quote = ref(props.initial)
const conflicts = computed(() => props.couponConflicts?.(quote.value) || [])
const original = ref(props.initial)
const preview = ref(false)
const draft = ref(makeDraft(props.initial.lines))
const percent = ref(props.initial.dropPercent)
const lastRead = ref(props.initial.capturedAt || 0)
const paste = ref(""), error = ref(""), busy = ref(false), dirty = ref(false), opened = ref(false)
const results = ref(null), inputs = ref(null)
const filled = computed(() => draft.value.filter(x => x.value.trim()).length)
const autoRead = computed(() => !opened.value && !paste.value.trim() &&
  (dirty.value ? preview.value && !filled.value : !filled.value || !!quote.value.capturedAt))
const scenario = computed(() => quote.value.scenarios.find(x => x.dropPercent === quote.value.dropPercent))
const mode = computed(() => quote.value.capturedAt ? "购物车实价"
  : ({ entered: "全部已填", history: "历史报价", mixed: "混合试算" })[quote.value.priceSource])
const opportunities = computed(() => quote.value.opportunities.filter(x => x.mark === "held" ||
  (!x.gapCents && x.simulatedGapCents)))
const alternatives = computed(() => quote.value.topups.filter(x => {
  const changes = quote.value.replan?.changes
  return changes?.length !== 1 || x.code !== changes[0].code || x.actual !== changes[0].actual
}))
const diff = v => (v > 0 ? "多付 " : v < 0 ? "少付 " : "持平") + (v ? money(Math.abs(v)) : "")
const priceLabel = x => x.extrapolated ? "按券前小计推算，改量后请重新核价" : "改量后请在商城核价"

function makeDraft(lines) {
  return lines.map(x => ({ ...x, value: x.entered ? (x.amountCents / 100).toFixed(2) : "" }))
}

function changed() {
  dirty.value = true
  error.value = ""
}

function clear() {
  for (const x of draft.value) {
    x.value = ""
    x.excluded = false
  }
  paste.value = ""
  changed()
}

function previewPlan() {
  const changes = new Map(quote.value.replan.changes.map(x => [x.code, x.actual]))
  draft.value = draft.value.map(row => ({
    ...row, actual: changes.get(row.code) ?? row.actual, value: "", historicalCents: null
  }))
  preview.value = true
  opened.value = false
  paste.value = ""
  changed()
  nextTick(() => inputs.value?.scrollIntoView({block: "start"}))
}

function restoreOriginal() {
  quote.value = original.value
  draft.value = makeDraft(original.value.lines)
  percent.value = original.value.dropPercent
  preview.value = dirty.value = opened.value = false
  error.value = paste.value = ""
}

function collect() {
  return draft.value.filter(x => x.value.trim() || x.excluded).map(x => {
    const value = x.value.trim().replace(/^[¥￥]\s*/, "")
    if (!/^\d{1,8}(?:\.\d{1,2})?$/.test(value) || Number(value) <= 0 || Number(value) > 10000000) {
      throw Error(x.code + " 请填写该行折后、用券前的小计（元），最多两位小数")
    }
    const [yuan, fen = ""] = value.split(".")
    return { code: x.code, qty: x.actual, amountCents: Number(yuan) * 100 + Number(fen.padEnd(2, "0")), excluded: !!x.excluded }
  })
}

// 只有明确粘贴或上传表格时才允许部分行沿用历史价。购物车和补量复核必须逐行完全一致。
function matchBatch(rows, complete) {
  const missing = new Map(draft.value.map(x => [x.code, x]))
  const matched = rows.map(row => {
    const expected = missing.get(row.code)
    if (!expected) throw Error(row.code + " 不在本批清单或重复，请核对勾选的商品")
    if (expected.actual !== row.qty) {
      throw Error(row.code + " 实购量不符，本批为 " + expected.actual + " 件，读取到 " + row.qty + " 件")
    }
    missing.delete(row.code)
    return { ...row, excluded: !!expected.excluded }
  })
  if (complete && missing.size) {
    throw Error("缺少 " + [...missing.keys()].slice(0, 3).join("、") + "，请勾选完整的 " + draft.value.length + " 行")
  }
  return matched
}

async function calculate(source = "manual", file = null, snapshot = null) {
  if (busy.value) return
  busy.value = true
  error.value = ""
  try {
    const cart = source === "cart"
    let observed, capturedAt
    if (source === "manual") {
      observed = collect()
    } else {
      const path = cart ? "/api/market/cart" : "/api/market/parse"
      if (file && file.size > (cart ? 65536 : 2097152)) {
        throw Error(cart ? "请选择扩展保存的 cart-v1.json" : "请使用 2 MB 以内的单批表格")
      }
      const data = snapshot ?? (file ? await upload(path, { file }, {}, { quiet: true })
        : await post(path, cart ? {} : { text: paste.value }, { quiet: true }))
      observed = matchBatch(data.rows, cart || preview.value)
      if (cart) {
        if (data.capturedAt <= lastRead.value) throw Error("没有更新的购物车，请在商城重新点击扩展")
        capturedAt = data.capturedAt
      }
    }
    if (preview.value && observed.length !== draft.value.length) {
      throw Error("补量后须重新核对所有行，请读取购物车或填完全部小计")
    }
    if (!Number.isInteger(percent.value) || percent.value < 1 || percent.value > 90) {
      if (observed.length !== draft.value.length) throw Error("模拟降幅须为 1 到 90 之间的整数")
      percent.value = props.initial.dropPercent
    }
    const batch = preview.value ? draft.value.map(x => ({code: x.code, qty: x.actual})) : props.batch
    const version = props.initial.version
    const res = await post("/api/market/estimate", {
      version, batch, observed, dropPercent: percent.value
    }, { quiet: true })
    const q = res.quote
    if (!q.complete || q.lines.length !== draft.value.length ||
        q.lines.some((x, i) => x.actual !== draft.value[i].actual || x.code !== draft.value[i].code)) {
      throw Error("清单或实购量已变，请返回并重新试算")
    }
    quote.value = { ...q, version, capturedAt }
    if (capturedAt) lastRead.value = capturedAt
    draft.value = makeDraft(q.lines)
    paste.value = ""
    opened.value = dirty.value = false
    if (!preview.value) {
      original.value = quote.value
      emit("apply", quote.value)
    }
    await nextTick()
    if (window.innerWidth < 761) results.value?.scrollIntoView({block: "start", behavior: "smooth"})
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function copyTemplate(){
 const text=["C 编码\t实购量\t折后券前小计（元）",...draft.value.map(x=>x.code+"\t"+x.actual+"\t")].join("\r\n")
 try{await navigator.clipboard.writeText(text)}catch{
   const el=document.createElement("textarea")
   el.value=text;document.body.append(el);el.select()
   const copied=document.execCommand("copy");el.remove()
   if(!copied){opened.value=true;paste.value=text;return toast("已生成模板，请选中复制")}
 }
 toast("已复制实购清单，在 Excel 第三列填券前小计即可")
}
function selectFile(e){
 const file=e.target.files[0]
 e.target.value=""
 if(file)calculate("sheet",file)
}
function close(){if(!busy.value)emit("close")}
async function applyTopup(changes, note = "") {
  if (busy.value) return
  busy.value = true
  try {
    const ok = await applyTopupToCart(changes, { note })
    if (ok) {
      emit("applied")
      emit("close")
    }
  } finally {
    busy.value = false
  }
}
function applyReplan() {
  const plan = quote.value?.replan
  if (!plan?.changes?.length) return
  applyTopup(plan.changes, `预计少付 ${money(plan.reduceCents)}，改量后请在商城核对实际折后价。`)
}
</script>
<template>
<Modal wide @close="close">
 <div class="row-title"><h3>折后核价</h3><button class="iconbtn" :disabled="busy" aria-label="关闭折后核价" @click="close">×</button></div>
 <p class="hint">{{title||"采购清单"}} · 单批核对折后、用券前的整行小计，不含运费。只做试算，不改购物车。</p>
 <div class="checkout-layout">
  <section class="checkout-inputs" ref="inputs">
   <div class="plan-review" v-if="preview">
    <strong>补量复核</strong>
    <button class="link" :disabled="busy" @click="restoreOriginal">返回原单</button>
    <small>按下方新数量勾选商品，重新点扩展。复核结果仅在此预览，原采购清单不变。</small>
   </div>
   <CartReader :busy="busy" :captured-at="!dirty ? quote.capturedAt : undefined" :subtotal="quote.subtotalCents"
     :automatic="autoRead" @read="file => calculate('cart',file)" @snapshot="data => calculate('cart', null, data)"/>
   <p v-if="error" class="bad checkout-error" role="alert">{{error}}</p>
   <div class="actions">
    <b>实购 {{draft.length}} 行</b>
    <span class="spacer"></span>
    <button class="link" @click="copyTemplate" :disabled="busy">复制模板</button>
    <button class="link" @click="opened=!opened" :aria-expanded="opened" :disabled="busy">粘贴表格</button>
    <button class="link" @click="$refs.file.click()" :disabled="busy">导入文件</button>
    <input ref="file" type="file" hidden accept=".csv,.tsv,.xlsx,.txt" @change="selectFile" aria-label="导入折后券前小计">
   </div>
   <section class="checkout-paste" v-if="opened">
    <small>依次复制 C 编码、实购量、折后券前小计（元）三列。导入成功将替换本批已填金额，空缺行按历史价。</small>
    <textarea :disabled="busy" v-model="paste" aria-label="粘贴折后明细" :placeholder="'C 编码\t实购量\t折后券前小计\nC12345\t20\t20.56'" rows="3" maxlength="65000"></textarea>
    <button class="btn btn-sm" :disabled="busy||!paste.trim()" @click="calculate('sheet')">导入并核价</button>
   </section>
   <div class="checkout-grid checkout-labels"><span>商品与实购量</span><span>历史小计</span><span>券前小计（元）</span></div>
   <div class="checkout-rows">
    <div class="checkout-grid" v-for="x in draft" :key="x.code">
     <div><b>{{x.code}} × {{x.actual}}</b><small>{{x.model}}</small><small v-if="x.brandWarning" class="warn">{{x.brandWarning}}</small></div>
     <span>{{money(x.historicalCents)}}</span>
     <div>
      <input type="text" inputmode="decimal" maxlength="14" v-model="x.value" :aria-label="x.code+' 折后券前小计'" :disabled="busy" :placeholder="preview?'待复核':'按历史价'" @input="changed" @keydown.enter.prevent="calculate()">
      <label v-if="x.value||x.excluded"><input type="checkbox" v-model="x.excluded" @change="changed" :disabled="busy"> 不计券</label>
     </div>
    </div>
   </div>
   <div class="actions checkout-actions"><small>已填 {{filled}} / {{draft.length}} 行</small><span class="spacer"></span><button class="link" :disabled="busy" @click="clear">清空金额</button></div>
   <p v-if="preview && filled<draft.length" class="hint">补量后请读取最新购物车，或填写每行新小计。</p>
   <p v-else-if="filled<draft.length" class="checkout-config">
     <label>未填行模拟再降 <input type="number" min="1" max="90" step="1" v-model.number="percent" aria-label="模拟额外降价百分比" @input="changed" :disabled="busy"> %</label>
     <small>仅测试门槛风险。已填小计不会再打折。</small>
   </p>
   <p v-else class="hint">已填全部行，按输入金额计算。商城明确不参与活动的商品可勾选「不计券」。</p>
   <button class="btn btn-blue" :disabled="busy" @click="calculate()">{{busy?"正在核对…":"重新核价"}}</button>
   <p class="hint">支持粘贴 Excel 三列，或导入 CSV、TSV、XLSX 纯值。不会加购、领券或下单。</p>
  </section>
  <section class="checkout-results" ref="results" aria-live="polite">
   <div v-if="dirty" class="hint">{{preview ? '等待读取改量后的购物车。' : '金额或条件已改动，点击「重新核价」查看结果。'}}</div>
   <template v-else-if="conflicts.length">
    <p>{{mode}} · 券前小计 <b>{{money(quote.subtotalCents)}}</b></p>
    <p v-for="(name,i) in conflicts" :key="i" class="warn">{{name}} · 这张券也出现在其他批次，只能抵扣一次。</p>
    <p class="hint">请选一批用券。其余批次填入相关商品的券前小计，勾选「不计券」后重新核价。</p>
   </template>
   <template v-else>
    <div class="checkout-pay"><span>{{mode}} · 券后估计<b>{{money(quote.payCents)}}</b></span>
      <span v-if="quote.enteredCount" :class="quote.payChangeCents>0?'warn':''">历史 {{money(quote.historical.payCents)}}<strong>{{diff(quote.payChangeCents)}}</strong></span>
    </div>
    <p>商品 {{money(quote.subtotalCents)}} · 已领抵扣 {{money(quote.discountCents)}}</p>
    <p class="review-diff" v-if="preview">较原单券后 {{money(original.payCents)}}，{{diff(quote.payCents-original.payCents)}}</p>
    <CartPlan v-if="quote.replan" :plan="quote.replan" :busy="busy" :can-apply="!batch" @preview="previewPlan" @apply="applyReplan"/>
    <p v-if="quote.staleCoupons" class="warn">活动记录过期或尚未更新，暂停抵扣。</p>
    <p v-if="quote.lines.some(x=>x.brandWarning)" class="warn">部分商品的品牌待核对，暂不参与抵扣和补量。</p>
    <p v-if="quote.priceSource==='mixed'" class="warn">还有 {{quote.lines.length-quote.enteredCount}} 行按历史价，整单金额仍需核实。</p>
    <p v-for="c in quote.lost" :key="c.key" class="warn coupon-loss">{{c.brand}} · {{shortMoney(c.faceCents)}} 券{{c.reason}}<template v-if="c.gapCents">，差 {{money(c.gapCents)}}</template></p>
    <p v-for="c in quote.gained" :key="c.key" class="good">改用 {{c.name}}，抵扣 {{money(c.savingCents)}}</p>
    <div class="margin-item" v-for="c in opportunities" :key="c.key">
     <div><b>{{c.name}}</b><span :class="c.gapCents?'warn':''">{{c.gapCents?'差 '+money(c.gapCents):'余 '+money(c.marginCents)}}</span></div>
     <div class="margin-meter"><i :class="{miss:c.gapCents}" :style="{width:Math.min(100,c.subtotalCents*100/Math.max(c.thresholdCents,1))+'%'}"></i></div>
     <small>计券 {{money(c.subtotalCents)}} / 满 {{money(c.thresholdCents)}} · {{c.mark!=='held'?'未确认持券':quote.applied.some(x=>x.key===c.key)?'本次已计入':'本次未计入'}}</small>
     <small v-if="!c.gapCents&&c.enteredRows===0&&c.thresholdCents">按合计估算，约可承受 {{c.headroomPct}}% 降幅</small>
     <small v-if="!c.gapCents&&c.simulatedGapCents" class="warn">模拟降 {{quote.dropPercent}}% 后差 {{money(c.simulatedGapCents)}}</small>
    </div>
    <p class="hint" v-if="!opportunities.length&&!quote.lost.length">本批没有可计入的已领券。请在「立创领券」核对持券状态。</p>
    <p v-if="quote.replan && alternatives.length" class="hint">其他单项选择，不能与自动配单叠加。</p>
    <div v-for="x in alternatives" :key="x.key+x.code" class="add-option">
     <div class="add-option-head">
      <b>{{x.code}} 加 {{x.extraQty}} 件，预计少付 {{money(x.reduceCents)}}</b>
      <button v-if="!batch" class="link" :disabled="busy" @click="applyTopup([{code:x.code,actual:x.actual,extraQty:x.extraQty}],'预计少付 '+money(x.reduceCents)+'，改量后请在商城核对实际折后价。')">采纳到清单</button>
     </div>
     <small>增至 {{x.actual}} 件，券后 {{money(x.payCents)}}，{{x.kind==='tier'?'进入更低单价阶梯':'超门槛 '+money(x.marginCents)}}。{{priceLabel(x)}}。</small>
     <small class="warn" v-if="x.lost?.length">少用 {{x.lost.length}} 张原券，已计入比较。</small>
     <small class="warn" v-if="x.priceRisk||x.simulatedGapCents">{{topupRisk(x,quote.dropPercent)}}</small>
     <small class="warn" v-if="!x.reachesShippingAmount">补量后的实付未达 9.90 元，请比较运费。</small>
    </div>
    <template v-if="quote.scenarios.length">
     <h4>未填行降价后</h4>
     <div class="discount-grid"><small>降幅</small><small>券后估计</small><small>较当前</small></div>
     <div v-for="x in quote.scenarios" :key="x.dropPercent" class="discount-grid" :class="{primary:x===scenario,warn:x.lost.length||x.shippingAtRisk}">
      <b>−{{x.dropPercent}}%</b><span>{{money(x.payCents)}}</span><span>{{diff(x.payChangeCents)}}</span>
      <small v-for="c in x.lost" :key="c.key">{{c.brand}} · {{shortMoney(c.faceCents)}} 券{{c.gapCents?'差 '+money(c.gapCents):c.reason}}</small>
      <small v-if="x.gained.length">改用 {{x.gained.map(c=>c.name).join('、')}}</small>
      <small v-if="x.shippingAtRisk">不再满足邮费金额门槛</small>
     </div>
     <div v-for="x in quote.protection" :key="x.key+x.code" class="add-option">
      <b>防降 {{quote.dropPercent}}% · {{x.code}} 可加 {{x.extraQty}} 件</b>
      <small>按该降幅少付 {{money(x.reduceCents)}}，券后 {{money(x.payCents)}}。若未降价，{{diff(x.normalChangeCents)}}。</small>
      <small v-if="!x.reachesShippingAmount" class="warn">补量后仍需核算运费。</small>
     </div>
    </template>
    <p class="hint">{{quote.reachesShippingAmount?'当前未加量的订单已达 9.90 元，免邮资格待核实。':'当前未加量的订单不足 9.90 元，请核对运费。'}}{{quote.topups.length||quote.protection.length?'每条补量方案单独估算，勿叠加。':''}} 结算以商城为准。</p>
   </template>
  </section>
 </div>
 <div class="modal-actions"><button class="btn" :disabled="busy" @click="close">{{preview ? "结束预览" : dirty?"放弃未核价的修改":"完成"}}</button></div>
</Modal>
</template>
<style scoped>
.plan-review { display: grid; grid-template-columns: 1fr auto; gap: 4px; margin-bottom: 15px }
.plan-review small { grid-column: 1 / -1 }
.plan-review strong, .review-diff { color: var(--ink) }
.add-option-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; flex-wrap: wrap }
</style>
