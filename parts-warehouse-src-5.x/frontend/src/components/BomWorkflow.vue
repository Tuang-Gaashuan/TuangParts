<script setup>
import { computed, ref } from "vue"
import { localTime, number } from "../format.js"
import { money, purchaseTotals, shortMoney } from "../market.js"
import { state } from "../state.js"
import { useBomWorkflow } from "../features/purchase/useBomWorkflow.js"
import WorkflowCoverage from "../features/purchase/WorkflowCoverage.vue"
import WorkflowIssues from "../features/purchase/WorkflowIssues.vue"
import WorkflowTopups from "../features/purchase/WorkflowTopups.vue"
import CouponDraftActions from "../features/purchase/CouponDraftActions.vue"
import Modal from "./Modal.vue"

const props = defineProps({
  disabled:Boolean, compact:Boolean, highlight:Boolean, studioReady:Boolean, studioConnection:String, planName:String,
})
const emit = defineEmits(["applied", "staged", "savedOrder"])

const {
  open, pending, error, exportedDir, workflow, heading, sourceMode, selectedFile, sets, validSets,
  planKey, rules, ruleChanges, editingRules, canQuickOptimize, undoRules, quickOptimize, plan, catalogBatches, outdated,
  substitutesChecked, needsCheck, canApply, stageCount, choiceError,
  topups, topupsChecked, needsTopupCheck, needsSubstituteCheck, toggleTopupCoupon,
  lookupCode, chooseCode, toggleSubstitution,
  queryQuotes, stopQuotes, quoteProgress, quoteResult,
  close, openWith, switchSource, chooseFiles, run, applyToCart, saveAsReceiptOrder,
  exportPlan, stageToStudio,
} = useBomWorkflow(emit, props)
const fileInput = ref(null), dragging = ref(false)
const writing = computed(() => ["export", "stage", "save-order", "apply"].includes(pending.value))
const locked = computed(() => !!pending.value || editingRules.value)
const showPlan = computed(() => !!plan.value && !error.value && !outdated.value)
const showRules = computed(() => showPlan.value || (!!plan.value && !error.value && sourceMode.value === "file"))

function onPickFile(event) {
  const files = Array.from(event.target.files)
  event.target.value = ""
  chooseFiles(files)
}

function onDrop(event) {
  dragging.value = false
  chooseFiles(event.dataTransfer?.files)
}

const publicCount = computed(() => (plan.value?.batches || [])
  .reduce((count, batch) => count + batch.coupons.filter(c => c.mark !== "held").length, 0))
const selectedLines = computed(() => (plan.value?.batches || []).flatMap(b => b.lines || []))
const quantities = computed(() => purchaseTotals(selectedLines.value))
const rounded = computed(() => selectedLines.value.map(line => {
  const base = line.actual - (line.extraQty || 0)
  return {...line, base, surplus:base-line.requested}
}).filter(line => line.surplus > 0).sort((a,b) => b.surplus-a.surplus))
const minimumExtra = computed(() => rounded.value.reduce((sum,line) => sum+line.surplus,0))
const resolved = computed(() => new Set((plan.value?.substitutions || []).filter(s => s.resolvesAlert).map(s => s.fromCode)))
const external = computed(() => (workflow.value?.external || []).filter(row => !resolved.value.has(row.code)))
const omitted = computed(() => external.value.length)
const alerts = computed(() => {
  // 保留每一条未编码的需求。低库存等已计价提醒只出现在 alerts 中。
  const listed = new Set(external.value.map(row => row.kind + "|" + row.code))
  const others = (workflow.value?.alerts || []).filter(row =>
    !resolved.value.has(row.code) && !listed.has(row.kind + "|" + row.code))
  return [...external.value, ...others]
})
const shippingGap = computed(() => Math.max(0,990 - Math.max(0,...(plan.value?.batches || []).map(b => b.payCents))))
const quoteStamp = value => localTime(Date.parse(value) / 1000)

defineExpose({ openWith })
</script>

<template>
  <button class="btn" :class="{ 'btn-sm': compact, 'btn-blue': highlight }"
    :disabled="disabled || (state.cart.length > 0 && (!state.cartReady || state.cartConflict))"
    :aria-busy="!open && !!pending" @click="openWith(state.cart.length ? 'cart' : 'file')">
    {{ !open && pending ? '分析中…' : '智能配单' }}
  </button>
  <Modal v-if="open" wide @close="!writing && close()">
    <header class="wf-head">
      <h3 tabindex="-1" ref="heading" data-initial-focus>BOM 智能配单</h3>
      <span v-if="plan && !outdated">
        <span v-if="editingRules" class="wf-muted">上次计算 · </span>
        <b class="good">可配 {{number(plan.lineCount)}} 项</b>
        <span v-if="omitted" class="warn"> · 待核对 {{number(omitted)}} 项</span>
      </span>
    </header>
    <div class="wf-body" :class="{dragging:dragging && !pending}"
      @dragover.prevent.stop="dragging=true" @dragleave.self="dragging=false" @drop.prevent.stop="onDrop"
      :aria-busy="pending === 'run' || pending === 'live' || pending === 'adjusting'">
      <div class="wf-source">
        <div class="mode-seg" role="group" aria-label="输入来源">
          <button :class="{ active: sourceMode === 'cart' }" :aria-pressed="sourceMode==='cart'" :disabled="!!pending || !state.cart.length"
            @click="switchSource('cart')">当前采购清单 ({{ state.cart.length }})</button>
          <button :class="{ active: sourceMode === 'file' }" :aria-pressed="sourceMode==='file'" :disabled="!!pending"
            @click="switchSource('file')">上传 BOM 文件</button>
        </div>
        <template v-if="sourceMode === 'file'">
          <input ref="fileInput" type="file" accept=".csv,.tsv,.xlsx,.xlsm" hidden aria-label="智能配单文件" :disabled="!!pending" @change="onPickFile">
          <button class="btn btn-sm wf-file" :title="selectedFile?.name" :disabled="!!pending" @click="fileInput?.click()">
            {{ selectedFile ? selectedFile.name : '选择 CSV / XLSX' }}
          </button>
          <label class="wf-sets">套数 <input v-model.number="sets" type="number" step="1" min="1" max="1000" :aria-invalid="!validSets" :disabled="!!pending"></label>
          <button v-if="selectedFile" class="btn btn-sm btn-blue" :disabled="!!pending || !validSets || editingRules" @click="run({ fetchLive: !!workflow?.fetchLive })">重新分析</button>
        </template>
      </div>

      <p v-if="pending === 'run' || pending === 'live'" role="status">
        {{ pending === 'live' ? '正在读取库外实时报价并复核…' : quoteResult ? '正在用已返回的报价重新配单…' : '正在核对物料、匹配替代料并计算分批用券方案…' }}
      </p>
      <p v-else-if="sourceMode === 'file' && !validSets" role="alert" class="warn">套数必须是 1 到 1000 的整数。</p>
      <p v-else-if="error || outdated" role="alert" class="warn">
        {{ error || (sourceMode === 'file' ? '套数或报价条件已变化，' + (editingRules ? '请应用并计算。' : '请重新分析。') : '清单或报价条件已变化，请重新运行。更换清单后会重置用券条件。') }}
      </p>
      <p v-else-if="sourceMode === 'file' && !workflow" class="wf-desc">
        拖入或选择立创/嘉立创导出的 BOM（CSV / TSV / XLSX / XLSM），自动跳过 DNP，按套数计算用量和用券方案。需要加量时可开启「试算凑单」。
      </p>
      <template v-if="showPlan">
        <p v-if="workflow.sourceLines" class="wf-import">
          <span v-if="workflow.bomSheet">工作表「{{workflow.bomSheet}}」</span>
          <span><template v-if="workflow.sourceMode==='file'">{{workflow.sets}} 套 · </template>{{number(workflow.sourceLines)}} 行 · 需求 {{number(workflow.sourceQuantity)}} 件</span>
          <span v-if="workflow.dropped">跳过 {{workflow.dropped}} 行不贴装项</span>
          <span v-if="workflow.fromQuote">按原板位号还原用量</span>
          <span v-if="workflow.mergedBoardRows">合并 {{workflow.mergedBoardRows}} 行跨板采购</span>
        </p>
        <p v-if="workflow.partialRefs" class="warn wf-note">{{workflow.partialRefs}} 行数量多于列出的位号，已按数量列计算，请核对。</p>
        <WorkflowCoverage :workflow="workflow" :disabled="locked" :progress="quoteProgress" :result="quoteResult"
          @query="queryQuotes" @stop="stopQuotes"/>
        <p v-if="workflow.liveWarning" class="warn wf-note">{{ workflow.liveWarning }}</p>
      </template>
      <template v-if="showRules">
        <div class="wf-controls" role="group" aria-label="方案与用券条件">
          <div class="mode-seg" role="group" aria-label="配单方案">
            <button v-for="k in ['conservative', 'balanced', 'aggressive']" :key="k"
              :class="{ active: planKey === k }" :aria-pressed="planKey === k"
              :disabled="!!pending" @click="planKey = k">{{ workflow.plans[k].label.replace('版', '') }}</button>
          </div>
          <label class="wf-check"><input type="checkbox" v-model="rules.includePublic" :disabled="!!pending || (workflow.staleCoupons && !rules.includePublic)"><span>试算未领券</span></label>
          <label v-if="Array.isArray(plan.topups)" class="wf-check"><input type="checkbox" v-model="rules.allowTopup" :disabled="!!pending || (workflow.staleCoupons && !rules.allowTopup)"><span>试算凑单</span></label>
          <label class="wf-check"><input type="checkbox" v-model="rules.includeStudent" :disabled="!!pending || (workflow.staleCoupons && !rules.includeStudent)"><span>学生认证券</span></label>
          <label class="wf-check"><input type="checkbox" v-model="rules.includeNewcomer" :disabled="!!pending || (workflow.staleCoupons && !rules.includeNewcomer)"><span>品牌新人券</span></label>
          <button v-if="canQuickOptimize" class="btn btn-sm wf-quick" :disabled="!!pending"
            title="一起试算未领券、凑单和同封装候选，保留已排除的券和料号" @click="quickOptimize">一键省钱试算</button>
        </div>
      </template>
      <template v-if="showPlan">
        <p v-if="workflow.staleCoupons" class="warn wf-note">券数据过期或尚未加载，本次未抵扣。请在「立创领券」刷新活动。</p>
        <p v-else-if="publicCount" class="warn wf-note" role="status">含 {{ publicCount }} 张未确认持有的券，领券后才能按试算金额抵扣。</p>
        <p v-else-if="!workflow.includePublic && !editingRules" class="wf-desc">仅计已领券。可多选条件后一起计算。<template v-if="canQuickOptimize">「一键省钱试算」会一起试算未领券、凑单和同封装候选。</template></p>
        <p v-if="planKey !== 'conservative' || workflow.includePublic || editingRules" class="wf-desc">{{ plan.description }}</p>

        <p v-if="omitted" role="status" class="warn wf-note">{{omitted}} 项待补采，未计入金额和待收货单。导出时会另附清单。</p>
        <dl v-if="plan.lineCount" class="wf-sums" aria-live="polite" aria-atomic="true">
          <div><dt>{{topups.length ? '加量后商品小计' : '券前商品小计'}}</dt><dd>{{ money(plan.goodsCents) }}</dd></div>
          <div><dt>抵扣 · {{ plan.couponCount }} 张 / {{ plan.batchCount }} 批</dt><dd class="good">{{ plan.discountCents ? '−' : '' }}{{ money(plan.discountCents) }}</dd></div>
          <div><dt>{{ omitted ? (publicCount ? '已核项领券后小计' : '已核价小计') : publicCount ? '领券后试算' : '预计商品合计' }} · 未含运费</dt><dd>{{ money(plan.payCents) }}</dd></div>
        </dl>
        <p v-if="plan.lineCount" class="wf-meta">
          <template v-if="plan.comparable === false">此方案补入了原先无法核价的物料，合计金额无法直接比较</template>
          <template v-else-if="plan.netSaveCents > 0">较原料号券前价 {{money(plan.baselineCents)}} 节省 <b class="good">{{ money(plan.netSaveCents) }}</b></template>
          <template v-else-if="plan.netSaveCents < 0">较原料号券前价 {{money(plan.baselineCents)}} 多付 <b class="warn">{{ money(-plan.netSaveCents) }}</b></template>
          <template v-if="plan.comparable === false || plan.netSaveCents"> · </template>
          已核项需求 {{ number(quantities.requested) }} 件，实购 {{ number(quantities.actual) }} 件
          <template v-if="plan.substitutions.length"> · 替换 {{ plan.substitutions.length }} 项</template>
        </p>
        <p v-else class="wf-meta">暂时没有可配单的物料。请先核对下方明细，或导出补采表。</p>
        <p v-if="plan.batchCount>1" class="wf-desc">
          {{shippingGap ? '最接近参考额的一批还差 '+money(shippingGap) : '已有单批达到 ¥9.90 参考额'}}。各批金额不能相加，运费券和绑定发货仍需在商城确认。
        </p>

        <details v-if="rounded.length" class="wf-section wf-rounded">
          <summary>起购和倍数取整 · {{number(rounded.length)}} 项多买 {{number(minimumExtra)}} 件</summary>
          <p class="wf-desc">以下为按商城规则取整后的数量，不含凑单。按多买件数从高到低排列。</p>
          <div class="wf-row" v-for="line in rounded" :key="line.code">
            <div><b>{{line.code}}</b> · {{line.model}}
              <small>需求 {{number(line.requested)}} 件<template v-if="line.minimum && line.multiple"> · 起购 {{number(line.minimum)}} 件 · 倍数 {{number(line.multiple)}}</template></small>
            </div>
            <div>取整至 {{number(line.base)}} 件 · 多买 {{number(line.surplus)}} 件</div>
          </div>
        </details>
        <WorkflowTopups v-if="topups.length || (!workflow.staleCoupons && (workflow.allowTopup || (rules.allowTopup && workflow.excludedTopupCoupons?.length)))" v-model="topupsChecked"
          :topups="topups" :excluded="workflow.excludedTopupCoupons" :draft="rules.excludeTopupCoupons" :editing="editingRules"
          :disabled="!!pending || (Array.isArray(plan.topups) && !rules.allowTopup)" @toggle="toggleTopupCoupon"/>

        <WorkflowIssues v-if="alerts.length" :rows="alerts" :lookup="workflow.quoteSource ? lookupCode : undefined"
          :disabled="locked" @choose="chooseCode"/>

        <details v-if="workflow.codeChoices?.length" class="wf-section" open>
          <summary>已确认补码 · {{ workflow.codeChoices.length }} 项</summary>
          <p class="wf-desc">{{sourceMode === 'cart' ? '采纳到采购清单后才会写入。' : '仅用于本次配单，原文件保持不变。'}}</p>
          <div class="wf-row" v-for="choice in workflow.codeChoices" :key="choice.line">
            <div>第 {{choice.line}} 行 · {{choice.model}} → <b>{{choice.code}}</b></div>
            <button class="btn btn-sm" :disabled="locked" :title="'撤销第 '+choice.line+' 行的 '+choice.code"
              @click="chooseCode({line:choice.line, model:choice.model})">撤销补码</button>
          </div>
        </details>

        <details v-if="plan.substitutions.length" class="wf-section" open>
          <summary>候选替代料 · {{ plan.substitutions.length }} 项</summary>
          <div class="wf-row" v-for="s in plan.substitutions" :key="s.fromCode + s.toCode">
            <div>
              <b>{{ s.fromCode }}</b> → <b>{{ s.toCode }}</b>
              <span class="tag" :class="s.risk === 'check_footprint' ? 'amber' : ''">{{ s.risk === 'check_footprint' ? '核对焊盘' : '参数匹配' }}</span>
              <small>{{ s.fromModel }} → {{ s.toModel }}（{{ s.toBrand }}）· {{ s.reason }}</small>
            </div>
            <div class="wf-sub-action">
              <span v-if="s.resolvesAlert" class="good">可解决缺料</span>
              <span v-else>{{ money(s.fromCents) }} → {{ money(s.toCents) }}</span>
              <button v-if="workflow.excludedSubstitutions" class="btn btn-sm" :disabled="locked"
                :title="'保留原料号 '+s.fromCode" @click="toggleSubstitution(s.fromCode)">排除替换</button>
            </div>
          </div>
        </details>

        <details v-if="workflow.excludedSubstitutions?.length" class="wf-section" open>
          <summary>保留原料号 · {{workflow.excludedSubstitutions.length}} 项</summary>
          <div v-for="code in workflow.excludedSubstitutions" :key="code" class="wf-row">
            <div><b>{{code}}</b></div>
            <div>
              <button class="btn btn-sm" :disabled="locked" :title="'重新为 '+code+' 匹配候选'"
                @click="toggleSubstitution(code)">恢复候选</button>
            </div>
          </div>
        </details>

        <label v-if="plan.substitutions.length" class="wf-check wf-confirm">
          <input type="checkbox" v-model="substitutesChecked" :disabled="locked">
          <span>我已核对这 {{ plan.substitutions.length }} 项替代料，可用于存单、提交或导出</span>
        </label>

        <details v-if="plan.skippedCoupons?.length" class="wf-section">
          <summary>未采用的券 · {{ plan.skippedCoupons.length }} 张</summary>
          <div class="wf-row" v-for="(sk, i) in plan.skippedCoupons" :key="i">
            <div><b>{{ sk.brand }}</b> · {{ sk.name }}<small>{{ sk.reason }}</small></div>
          </div>
        </details>

        <section v-for="b in plan.batches" :key="b.index" class="wf-section wf-batch">
          <div class="wf-batch-head">
            <h4>{{ b.name }} · {{ b.lines.length }} 项</h4>
            <span class="tag" :class="b.reachesShipping ? 'green' : 'amber'">{{ b.reachesShipping ? '达到免邮参考额 ¥9.90' : '未达免邮参考额 ¥9.90' }}</span>
            <span v-if="b.overCouponLimit" class="tag red">超 5 张券上限</span>
            <span class="spacer"></span>
            <b>{{ money(b.payCents) }}</b>
          </div>
          <small class="wf-muted">小计 {{ money(b.goodsCents) }} · 抵扣 {{ money(b.discountCents) }} · 用券 {{ b.coupons.length }} 张</small>
          <div v-for="cp in b.coupons" :key="cp.id" class="wf-coupon">
            <span><span class="tag" :class="cp.mark === 'held' ? 'green' : 'amber'">{{ cp.mark === 'held' ? '已领' : '未领试算' }}</span> 券 {{ cp.id }} · {{ cp.brand }} <span v-if="cp.condition" class="warn">[{{ cp.condition }}]</span> <span v-if="cp.discountRisk10" class="tag amber" title="若立创结算打9折将跌破券门槛，导入后可用「采购表复核」按实价补齐">9折易掉券</span></span>
            <span class="good">满 {{ shortMoney(cp.thresholdCents) }} 减 {{ shortMoney(cp.faceCents) }}（余量 {{ money(cp.marginCents) }}）</span>
          </div>
          <details class="wf-lines">
            <summary>查看本批 {{ b.lines.length }} 项明细（其中库内 {{ b.catalogLines.length }} 项可直交工作台）</summary>
            <div class="wf-row" v-for="ln in b.lines" :key="ln.code">
              <div><b>{{ ln.code }}</b> · {{ ln.model }}
                <small>{{[ln.brand,ln.package,ln.inCatalog ? 'PartsStudio 目录' : '立创报价',quoteStamp(ln.quotedAt)].filter(Boolean).join(' · ')}}</small>
                <small>需求 {{ ln.requested }} · 实购 {{ ln.actual }}<span v-if="ln.extraQty">（凑 +{{ ln.extraQty }}）</span></small>
              </div>
              <div>{{ money(ln.amountCents) }}</div>
            </div>
          </details>
        </section>
      </template>
    </div>
    <div v-if="editingRules && showRules" class="modal-actions wf-foot wf-editing">
      <button class="btn" @click="close">关闭</button>
      <CouponDraftActions :count="ruleChanges" :pending="!!pending" :error="choiceError" :outdated="outdated"
        :invalid="sourceMode === 'file' && !validSets"
        @undo="undoRules" @apply="run({applyRules:true})"/>
    </div>
    <div v-else class="modal-actions wf-foot">
      <small v-if="pending === 'adjusting'" role="status" class="wf-stage-note">正在按本次选择重新配单…</small>
      <small v-else-if="choiceError && !outdated" class="warn" role="alert">{{choiceError}}</small>
      <small v-else-if="exportedDir && !outdated" class="good" role="status">已导出至 {{ exportedDir }}</small>
      <small v-else-if="needsTopupCheck && !outdated" class="warn">{{ needsSubstituteCheck ? '请分别确认凑单加量和候选替代料。' : '请先核对凑单加量，或关闭「试算凑单」。' }}</small>
      <small v-else-if="needsSubstituteCheck && !outdated" class="warn">请先核对候选替代料，或切回原始料号。</small>
      <small v-else-if="workflow && plan && !outdated && stageCount<plan.lineCount" class="wf-stage-note">PartsStudio 可提交 {{stageCount}} / {{plan.lineCount}} 项，另 {{plan.lineCount-stageCount}} 项仅导出或存单。</small>
      <small v-else-if="workflow && plan?.lineCount && !outdated">Excel 可直接导入立创 BOM 配单。存单后可按实际数量收货。</small>
      <button class="btn" :disabled="writing" @click="close">关闭</button>
      <button class="btn" v-if="canApply && !outdated" :disabled="!!pending || needsCheck" @click="applyToCart">采纳到采购清单</button>
      <button class="btn" v-if="workflow && plan?.lineCount && !outdated" :disabled="!!pending || needsCheck" @click="saveAsReceiptOrder">
        {{ pending === 'save-order' ? '保存中…' : '存为待收货单' }}
      </button>
      <button class="btn" v-if="workflow && plan && !outdated && catalogBatches.length"
        :disabled="!!pending || !studioReady || needsCheck" :title="studioReady ? '' : '请先连接 PartsStudio'"
        @click="stageToStudio">{{pending === 'stage' ? '提交中…' : stageCount < plan.lineCount ? '提交 '+stageCount+' 项至 PartsStudio' : '分批提交至 PartsStudio'}}</button>
      <button class="btn btn-blue" v-if="sourceMode === 'cart' && (error || outdated)" :disabled="!!pending || state.cartConflict" @click="run()">重新运行</button>
      <button class="btn btn-blue" v-else-if="workflow && plan && !outdated" :disabled="!!pending || needsCheck" @click="exportPlan">{{ pending === 'export' ? '导出中…' : plan.lineCount ? '导出分批立创表' : '导出补采表' }}</button>
    </div>
  </Modal>
</template>

<style scoped>
:global(.modal.modal-lg:has(> .wf-head)) {display:flex; flex-direction:column; width:min(820px,95vw); max-height:calc(100dvh - 24px)}
.wf-source .wf-file {display:block; flex:1 1 170px; min-width:0; max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
.wf-import {display:flex; flex-wrap:wrap; gap:4px 14px; margin:0 0 10px; color:var(--text-2); font-size:var(--fs-xs)}
.wf-body.dragging {outline:2px dashed var(--signal); outline-offset:-2px; background:var(--accent-soft)}
.wf-body.dragging > * {pointer-events:none}
.wf-head,.wf-foot,.wf-controls,.wf-source,.wf-row,.wf-batch-head,.wf-coupon {display:flex; align-items:center; gap:6px 12px; flex-wrap:wrap}
.wf-head {justify-content:space-between; margin-bottom:12px; color:var(--text-2); font-size:var(--fs-sm)}
.wf-head h3 {margin:0; outline:none; color:var(--text)}
.wf-body {overflow:auto; min-height:0; overscroll-behavior:contain; margin:-4px; padding:4px; overflow-wrap:anywhere;
  font-size:var(--fs-sm); line-height:1.6; font-variant-numeric:tabular-nums}
.wf-source {margin-bottom:10px; padding-bottom:10px; border-bottom:var(--separator)}
.wf-sets {display:inline-flex; align-items:center; gap:6px; font-size:var(--fs-sm); color:var(--text-2)}
.wf-sets input {width:64px; padding:4px 6px}
.wf-controls {margin-bottom:8px}
.wf-quick {margin-left:auto}
.wf-check {display:inline-flex; align-items:center; gap:6px; font-size:var(--fs-sm); color:var(--text-2); cursor:pointer}
.wf-confirm {margin:8px 0; font-weight:550; color:var(--ink)}
.wf-desc,.wf-muted {color:var(--text-2); font-size:var(--fs-xs); margin:4px 0}
.wf-note {margin:4px 0; font-size:var(--fs-xs)}
.wf-sums {display:flex; gap:12px 32px; align-items:baseline; flex-wrap:wrap; margin:10px 0 6px}
.wf-sums > div:last-child {margin-left:auto; text-align:right}
.wf-sums dt {color:var(--text-2)}
.wf-sums dd {font:600 calc(20px * var(--scale))/1.35 var(--num); margin:2px 0 0}
.wf-sums > div:last-child dd {font-size:calc(26px * var(--scale)); color:var(--ink)}
.wf-meta {margin:0 0 8px; color:var(--text-2)}
.wf-section {padding-top:10px; margin-top:12px; border-top:var(--bd)}
.wf-section summary {cursor:pointer; color:var(--ink); font-weight:550}
.wf-row {justify-content:space-between; align-items:baseline; padding:6px 0}
.wf-row + .wf-row {border-top:var(--separator)}
.wf-row > div:first-child {flex:1 1 200px; min-width:0}
.wf-row small {display:block; color:var(--text-2)}
.wf-sub-action {display:flex; gap:6px 12px; align-items:center; flex-wrap:wrap}
.wf-batch-head h4 {margin:0; font-size:var(--fs-base)}
.wf-coupon {justify-content:space-between; padding:4px 0; font-size:var(--fs-xs)}
.wf-lines {margin-top:6px; font-size:var(--fs-xs)}
.wf-lines summary {font-weight:500}
.warn {color:var(--warn)}
.good {color:var(--positive)}
.spacer {flex:1}
.modal .wf-foot {border-top:var(--bd); padding-top:10px; margin-top:12px; flex-shrink:0}
.wf-foot small {flex-basis:100%; min-width:0; overflow-wrap:anywhere; color:var(--text-2)}
.wf-foot .btn:first-of-type {margin-right:auto}
.wf-foot small.good {color:var(--positive)}
.wf-foot small.warn {color:var(--warn)}
@media (max-width:560px), (max-height:560px) {
  .modal .wf-foot {gap:6px; margin-top:8px; padding-top:8px}
  .wf-foot small:not(.warn):not(.good):not(.wf-stage-note) {display:none}
  .wf-foot small {overflow-wrap:anywhere; max-height:3em; overflow:auto}
  .wf-foot .btn {flex:1 1 auto; font-size:var(--fs-sm); padding-inline:8px}
  .wf-head {margin-bottom:6px}
  .wf-sums {gap:6px 16px}
  .wf-sums > div:last-child {display:flex; gap:12px; flex-wrap:wrap; align-items:baseline; justify-content:space-between; width:100%}
  .wf-source .mode-seg, .wf-controls .mode-seg {max-width:100%; flex-wrap:wrap}
}
@media (max-width:560px) {
  .modal .wf-foot.wf-editing {display:grid; grid-template-columns:auto minmax(0,1fr) minmax(0,1.2fr)}
  .wf-foot.wf-editing .btn:first-of-type {margin:0}
  .wf-editing :deep(.coupon-draft) {display:contents}
  .wf-editing :deep(.coupon-draft span) {grid-area:1 / 1 / 2 / -1}
  .modal .wf-editing :deep(.coupon-draft .btn) {min-width:0; padding-inline:4px; white-space:normal}
}
@media (max-height:480px) {
  .wf-foot:not(.wf-editing) {max-height:36dvh; overflow:auto}
  .wf-editing :deep(.draft-error) {max-height:3em; overflow:auto}
}
</style>
