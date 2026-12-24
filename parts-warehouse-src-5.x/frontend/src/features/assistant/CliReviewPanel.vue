<script>
import { ref as moduleRef } from "vue"
const cachedReview = moduleRef(null)
const STORAGE_CLI = "tp_assistant_cli"
const STORAGE_MODEL_PREFIX = "tp_assistant_model_"
</script>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { get, post } from "../../api.js"
import { applyWorkflowPlanToCart, flushCart, loadCart } from "../../services/cart.js"
import { money, openMarket } from "../../market.js"
import { go, state, toast } from "../../state.js"

const props = defineProps({
  hasCart: Boolean,
})

const clis = ref([])
const cliId = ref(readStorage(STORAGE_CLI))
const model = ref("")
const focus = ref("")
const includeStudent = ref(false)
const includeNewcomer = ref(false)
const loadingClis = ref(false)
const running = ref(false)
const verifying = ref({})
const lookingUp = ref("")
const applying = ref(false)
const error = ref("")
const review = cachedReview
const selected = ref(new Set())
const catalogHits = ref({})
const elapsed = ref(0)
let timer = null
let reqSeq = 0
let profileSeq = 0
let lookupSeq = 0
let cliSeq = 0
let reviewAbort = null

function readStorage(key) {
  try { return localStorage.getItem(key) || "" } catch { return "" }
}
function writeStorage(key, value) {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch {}
}

const availableClis = computed(() => clis.value.filter(c => c.available))
const activeCli = computed(() => clis.value.find(c => c.id === cliId.value) || null)
const canRun = computed(() => props.hasCart && !!cliId.value && !running.value && !!activeCli.value?.available)
const reviewStale = computed(() => review.value && review.value.cartVersion != null && review.value.cartVersion !== state.cartVersion)

const issueLabel = {
  reel_moq: "整盘起购",
  short_stock: "库存不足",
  no_code: "缺编码",
  unverified: "未核实",
  not_found: "未命中",
  low_stock: "低库存",
  other: "待核对",
}
const riskLabel = { low: "低风险", medium: "需核对", high: "高风险" }
const couponActionLabel = {
  keep: "保留",
  exclude_topup: "建议不凑",
  check_wallet: "核对持券",
  check_discount90: "9折复核",
}

const applyableFixes = computed(() => (review.value?.blockerFixes || []).filter(f =>
  f.verification?.canApply && f.cartLine && f.suggestedCode && f.suggestedCode !== f.fromCode
))
const checkedFixes = computed(() => applyableFixes.value.filter(f => selected.value.has(fixKey(f))))

function fixKey(f) {
  return `${f.cartLine}|${f.fromCode}|${f.suggestedCode || f.suggestedModel}`
}

function toggleFix(f) {
  const k = fixKey(f)
  const next = new Set(selected.value)
  if (next.has(k)) next.delete(k)
  else next.add(k)
  selected.value = next
}

watch(cliId, (id) => {
  if (!id) return
  writeStorage(STORAGE_CLI, id)
  model.value = readStorage(STORAGE_MODEL_PREFIX + id)
})
watch(model, (val) => {
  if (!cliId.value) return
  writeStorage(STORAGE_MODEL_PREFIX + cliId.value, val.trim())
})

watch(() => state.profileVersion, () => {
  profileSeq++
  reqSeq++
  lookupSeq++
  reviewAbort?.abort()
  reviewAbort = null
  stopTimer()
  running.value = false
  applying.value = false
  cachedReview.value = null
  selected.value = new Set()
  catalogHits.value = {}
  error.value = ""
  verifying.value = {}
  lookingUp.value = ""
  loadClis()
})

function startTimer() {
  stopTimer()
  elapsed.value = 0
  const started = Date.now()
  timer = setInterval(() => { elapsed.value = Math.floor((Date.now() - started) / 1000) }, 500)
}
function stopTimer() {
  if (timer) { clearInterval(timer); timer = null }
}
onBeforeUnmount(() => {
  stopTimer()
  reqSeq++
  lookupSeq++
  reviewAbort?.abort()
  reviewAbort = null
})

async function loadClis() {
  const seq = ++cliSeq
  const profile = profileSeq
  loadingClis.value = true
  try {
    const res = await get("/api/workflow/clis", null, { quiet: true })
    if (seq !== cliSeq || profile !== profileSeq) return
    clis.value = res.clis || []
    if (!availableClis.value.some(c => c.id === cliId.value)) {
      cliId.value = availableClis.value[0]?.id || ""
    }
    if (cliId.value) {
      model.value = readStorage(STORAGE_MODEL_PREFIX + cliId.value)
    }
  } catch (e) {
    if (seq === cliSeq && profile === profileSeq) error.value = e.message
  } finally {
    if (seq === cliSeq && profile === profileSeq) loadingClis.value = false
  }
}
onMounted(loadClis)

function cancelReview() {
  if (!running.value) return
  reqSeq++
  reviewAbort?.abort()
  reviewAbort = null
  stopTimer()
  running.value = false
  error.value = ""
  toast("已取消等待")
}

async function runReview() {
  if (!canRun.value) return
  reviewAbort?.abort()
  const ctrl = new AbortController()
  reviewAbort = ctrl
  const seq = ++reqSeq
  const profile = profileSeq
  lookupSeq++
  error.value = ""
  running.value = true
  catalogHits.value = {}
  lookingUp.value = ""
  startTimer()
  try {
    const cartOk = await loadCart()
    if (seq !== reqSeq || profile !== profileSeq) return
    if (!cartOk) throw Error("采购清单尚未保存，请先回采购页核对。")
    const flushOk = await flushCart()
    if (seq !== reqSeq || profile !== profileSeq) return
    if (!flushOk) throw Error("采购清单尚未保存，请先回采购页核对。")
    const res = await post("/api/workflow/cli-review", {
      cli: cliId.value,
      model: model.value.trim(),
      focus: focus.value.trim(),
      includeStudent: includeStudent.value,
      includeNewcomer: includeNewcomer.value,
    }, { quiet: true, signal: ctrl.signal })
    if (seq !== reqSeq || profile !== profileSeq) return
    review.value = res.review
    selected.value = new Set()
    toast(`${res.review.cliLabel} 复核完成`)
  } catch (e) {
    if (seq !== reqSeq || profile !== profileSeq || e?.name === "AbortError") return
    error.value = e.message
  } finally {
    if (reviewAbort === ctrl) reviewAbort = null
    if (seq === reqSeq && profile === profileSeq) {
      stopTimer()
      running.value = false
    }
  }
}

async function lookupCatalog(fix) {
  if (!fix.suggestedModel || lookingUp.value) return
  const key = fixKey(fix)
  const seq = ++lookupSeq
  const profile = profileSeq
  const targetReview = review.value
  lookingUp.value = key
  error.value = ""
  try {
    const res = await post("/api/studio/match", {
      q: fix.suggestedModel,
      need: { name: fix.suggestedModel, qty: fix.fromQty || 1 },
    }, { quiet: true })
    if (seq !== lookupSeq || profile !== profileSeq || review.value !== targetReview) return
    const hits = (res.parts || []).filter(p => p.fit?.rank !== 2).slice(0, 3)
    catalogHits.value = { ...catalogHits.value, [key]: hits }
    if (!hits.length) toast("目录未找到匹配料号", "error")
  } catch (e) {
    if (seq !== lookupSeq || profile !== profileSeq || review.value !== targetReview) return
    error.value = e.message
  } finally {
    if (seq === lookupSeq && profile === profileSeq) lookingUp.value = ""
  }
}

async function pickCatalogHit(fix, part) {
  const prevKey = fixKey(fix)
  fix.suggestedCode = part.code
  fix.suggestedModel = part.model || fix.suggestedModel
  fix.suggestedBrand = part.brand || fix.suggestedBrand
  const nextHits = { ...catalogHits.value }
  delete nextHits[prevKey]
  catalogHits.value = nextHits
  await verifyCode(fix, false)
}

async function verifyCode(fix, forceLive = false) {
  if (!fix.suggestedCode) return
  const key = fixKey(fix)
  if (verifying.value[key]) return
  const profile = profileSeq
  const targetReview = review.value
  verifying.value = { ...verifying.value, [key]: true }
  error.value = ""
  try {
    const res = await post("/api/workflow/cli-verify-code", {
      code: fix.suggestedCode,
      qty: fix.fromQty || 1,
      suggestedModel: fix.suggestedModel || "",
      forceLive: !!forceLive,
    }, { quiet: true })
    if (profile !== profileSeq || review.value !== targetReview) return
    fix.verification = res.verification
    if (res.verification?.canApply) {
      toast(`${fix.suggestedCode} 核实通过`)
    } else {
      toast(res.verification?.note || "未能核实该编码", "error")
    }
  } catch (e) {
    if (profile !== profileSeq || review.value !== targetReview) return
    error.value = e.message
  } finally {
    if (profile === profileSeq) {
      const next = { ...verifying.value }
      delete next[key]
      verifying.value = next
    }
  }
}

async function copySummary() {
  if (!review.value) return
  const lines = [
    `[${review.value.cliLabel}${review.value.model ? " · " + review.value.model : ""}] ${review.value.summary}`,
    ...(review.value.blockerFixes || []).map(f =>
      `- ${f.fromCode || "无码"} ${f.fromModel} → ${f.suggestedCode || "未定码"} ${f.suggestedModel || ""}：${f.reason}`),
    ...(review.value.couponActions || []).map(c =>
      `- 券 ${c.couponId || ""} ${c.brand} [${couponActionLabel[c.action] || c.action}]：${c.reason}`),
    ...(review.value.nextSteps || []).map((s, i) => `${i + 1}. ${s}`),
  ]
  const text = lines.join("\n")
  try { await navigator.clipboard.writeText(text) }
  catch {
    const el = document.createElement("textarea")
    el.value = text
    document.body.append(el)
    el.select()
    const ok = document.execCommand("copy")
    el.remove()
    if (!ok) return toast("复制失败", "error")
  }
  toast("已复制复核摘要")
}

async function applyChecked({ openWorkflow = false } = {}) {
  const chosen = checkedFixes.value
  if (!chosen.length) {
    if (openWorkflow) go("purchase", { openWorkflow: true })
    return
  }
  applying.value = true
  error.value = ""
  try {
    const substitutions = []
    const codeChoices = []
    for (const f of chosen) {
      if (f.fromCode) {
        substitutions.push({
          fromCode: f.fromCode,
          fromModel: f.fromModel || f.fromRowModel,
          toCode: f.suggestedCode,
          toModel: f.verification.actualModel || f.suggestedModel,
          toBrand: f.verification.actualBrand || f.suggestedBrand,
          reason: f.reason,
          risk: f.risk,
        })
      } else {
        codeChoices.push({
          line: f.cartLine,
          model: f.fromRowModel || f.fromModel,
          code: f.suggestedCode,
        })
      }
    }
    const ok = await applyWorkflowPlanToCart(substitutions, [], {
      note: `来自 ${review.value?.cliLabel || "AI"} 结构化复核（已本地校验编码与型号）`,
      codeChoices,
      expectedVersion: review.value?.cartVersion ?? state.cartVersion,
    })
    if (ok) {
      selected.value = new Set()
      if (openWorkflow) go("purchase", { openWorkflow: true })
    }
  } finally {
    applying.value = false
  }
}
</script>

<template>
  <section class="cli-panel" aria-label="AI 结构化复核">
    <div class="cli-head">
      <svg class="ic"><use href="#i-spark"/></svg>
      <h2>结构化复核</h2>
      <span v-if="availableClis.length" class="tag green">{{ availableClis.length }} 个可用</span>
      <button class="link cli-refresh" :disabled="loadingClis || running" @click="loadClis">刷新</button>
    </div>
    <p class="cli-desc">任选本机 CLI 或内置 AI 接口，聚焦难件与用券权衡，按固定格式填回并核验编码。</p>

    <div class="cli-controls">
      <select v-model="cliId" :disabled="running || loadingClis || !availableClis.length" aria-label="选择复核引擎">
        <option v-if="!availableClis.length" value="">无可用引擎</option>
        <option v-for="c in clis" :key="c.id" :value="c.id" :disabled="!c.available">
          {{ c.label }}{{ c.available ? '' : '（未就绪）' }}
        </option>
      </select>
      <label class="cli-check"><input type="checkbox" v-model="includeStudent" :disabled="running"><span>学生券</span></label>
      <label class="cli-check"><input type="checkbox" v-model="includeNewcomer" :disabled="running"><span>新人券</span></label>
    </div>

    <input v-model="model" class="cli-focus" maxlength="100" :disabled="running || !cliId"
      :placeholder="activeCli?.modelPlaceholder || '可选：指定模型名称'" aria-label="可选模型名称">

    <input v-model="focus" class="cli-focus" maxlength="300" :disabled="running"
      placeholder="补充要求（可选），例如：给整盘 MOS 找散买平替" aria-label="复核补充要求">

    <div class="cli-actions">
      <button class="btn btn-blue" :disabled="!canRun" @click="runReview">
        {{ running ? `复核中… ${elapsed}s` : review ? '重新复核' : '运行复核' }}
      </button>
      <button v-if="running" class="btn btn-sm" @click="cancelReview">取消</button>
      <button class="btn btn-sm" @click="go('purchase', { openWorkflow: true })">智能配单</button>
    </div>

    <p v-if="!hasCart" class="hint">当前采购清单为空，先加入待购物料或导入 BOM 后即可复核。</p>
    <p v-else-if="!loadingClis && !availableClis.length" class="warn">未检测到本机 CLI（Claude / Codex / Gemini / OpenCode），也可到「设置 → AI」配置内置接口。</p>
    <p v-if="error" class="bad cli-err" role="alert">{{ error }}</p>

    <div v-if="review" class="cli-result">
      <p v-if="reviewStale" class="warn cli-stale">清单已变更，当前展示的是旧版复核结果，建议重新复核。</p>
      <div class="cli-summary">
        <p>{{ review.summary }}</p>
        <small>
          {{ review.cliLabel }}<template v-if="review.model"> · {{ review.model }}</template> · 耗时 {{ review.elapsedSec }}s ·
          已核 {{ (review.coverage?.offlineCount || 0) + (review.coverage?.liveCount || 0) }} / {{ review.coverage?.lookupCount || 0 }} 组 ·
          初算 {{ review.balancedPlan?.payYuan != null ? '¥' + review.balancedPlan.payYuan.toFixed(2) : '-' }}
        </small>
      </div>

      <div v-if="review.blockerFixes?.length" class="cli-block">
        <h3>难件与替代建议（{{ review.blockerFixes.length }}）</h3>
        <article v-for="(f, i) in review.blockerFixes" :key="i" class="cli-card">
          <div class="cli-card-head">
            <label v-if="f.verification?.canApply && f.cartLine && f.suggestedCode && f.suggestedCode !== f.fromCode" class="cli-pick">
              <input type="checkbox" :checked="selected.has(fixKey(f))" @change="toggleFix(f)">
            </label>
            <span class="tag">{{ issueLabel[f.issueKind] || f.issueKind }}</span>
            <b class="cli-mpn">{{ f.fromCode || '无码' }} · {{ f.fromModel }}</b>
            <span class="tag" :class="f.risk === 'high' ? 'red' : f.risk === 'low' ? 'green' : 'amber'">{{ riskLabel[f.risk] || f.risk }}</span>
          </div>

          <div v-if="f.suggestedCode || f.suggestedModel" class="cli-target">
            <span>→ <b>{{ f.suggestedCode || '未定编码' }}</b> {{ f.suggestedModel }}<template v-if="f.suggestedBrand">（{{ f.suggestedBrand }}）</template></span>
          </div>
          <p class="cli-reason">{{ f.reason }}</p>
          <small v-if="f.caution" class="cli-caution">注意：{{ f.caution }}</small>

          <div class="cli-verify" :class="f.verification?.status">
            <span v-if="f.verification?.status === 'verified_catalog' || f.verification?.status === 'verified_cache'" class="good">
              ✓ {{ f.verification.actualModel }} · 实购 {{ f.verification.actualQty }} 件 · {{ money(f.verification.amountCents) }} · 库存 {{ f.verification.stock ?? '?' }}
            </span>
            <span v-else-if="f.verification?.status === 'model_mismatch'" class="bad">
              ✕ {{ f.verification.note }}
            </span>
            <span v-else class="hint">{{ f.verification?.note }}</span>
            <button v-if="f.verification?.canLiveVerify && f.suggestedCode" class="btn btn-sm"
              :disabled="!!verifying[fixKey(f)]" @click="verifyCode(f, true)">
              {{ verifying[fixKey(f)] ? '核实中…' : '联网核实' }}
            </button>
            <button v-else-if="!f.suggestedCode && f.suggestedModel" class="btn btn-sm"
              :disabled="!!lookingUp" @click="lookupCatalog(f)">
              {{ lookingUp === fixKey(f) ? '查找中…' : '查目录编码' }}
            </button>
          </div>

          <div v-if="catalogHits[fixKey(f)]?.length" class="cli-hits">
            <div v-for="hit in catalogHits[fixKey(f)]" :key="hit.code" class="cli-hit-row">
              <span><b>{{ hit.code }}</b> {{ hit.model }}<small v-if="hit.brand"> · {{ hit.brand }}</small></span>
              <button class="link" :disabled="!!verifying[fixKey({ ...f, suggestedCode: hit.code })]" @click="pickCatalogHit(f, hit)">选此码</button>
            </div>
          </div>
        </article>
      </div>

      <div v-if="review.couponActions?.length" class="cli-block">
        <h3>用券与凑单提醒（{{ review.couponActions.length }}）</h3>
        <div v-for="(c, i) in review.couponActions" :key="i" class="cli-coupon-row">
          <div>
            <span class="tag" :class="c.action === 'check_discount90' ? 'amber' : c.action === 'exclude_topup' ? 'red' : c.action === 'check_wallet' ? 'blue' : 'green'">
              {{ couponActionLabel[c.action] || c.action }}
            </span>
            <b>{{ c.brand }}</b>
            <small v-if="c.couponId">券 {{ c.couponId }}</small>
            <p>{{ c.reason }}</p>
            <small v-if="c.action === 'exclude_topup'" class="cli-coupon-hint">
              {{ c.canExcludeTopup ? '请到智能配单调整凑单策略；若未开启凑单可忽略。' : '若未开启凑单可忽略。' }}
            </small>
            <small v-else-if="c.action === 'check_discount90' || c.isDiscountRisk10" class="cli-coupon-hint">
              {{ c.isDiscountRisk10 ? '存在 9 折掉券风险，建议到采购表复核实价。' : '请导入报价表复核折后实价。' }}
            </small>
          </div>
          <button v-if="c.action === 'check_discount90' || (c.isDiscountRisk10 && c.action !== 'exclude_topup' && c.action !== 'check_wallet')" class="link" @click="go('purchase', { purchaseTab: 'sheets' })">复核 →</button>
          <button v-else-if="c.action === 'check_wallet'" class="link" @click="openMarket()">去同步 →</button>
          <button v-else-if="c.action === 'exclude_topup' || c.canExcludeTopup" class="link" @click="go('purchase', { openWorkflow: true })">去调整 →</button>
        </div>
      </div>

      <div v-if="review.nextSteps?.length" class="cli-block">
        <h3>下一步</h3>
        <ol class="cli-steps">
          <li v-for="(s, i) in review.nextSteps" :key="i">{{ s }}</li>
        </ol>
      </div>

      <div class="cli-foot">
        <button class="btn btn-blue" :disabled="!checkedFixes.length || applying" @click="applyChecked()">
          应用已选 {{ checkedFixes.length }} 项
        </button>
        <button class="btn" :disabled="applying" @click="applyChecked({ openWorkflow: true })">
          {{ checkedFixes.length ? '应用并重算 →' : '打开智能配单 →' }}
        </button>
        <button class="btn btn-sm" @click="copySummary">复制摘要</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.cli-panel { display: flex; flex-direction: column; gap: 10px; }
.cli-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cli-head h2 { margin: 0; font-size: var(--fs-base); color: var(--text); }
.cli-refresh { margin-left: auto; font-size: var(--fs-xs); }
.cli-desc { margin: 0; font-size: var(--fs-xs); color: var(--text-2); line-height: 1.5; }
.cli-controls { display: flex; align-items: center; gap: 8px 12px; flex-wrap: wrap; }
.cli-controls select { flex: 1 1 140px; min-width: 0; }
.cli-check { display: inline-flex; align-items: center; gap: 5px; font-size: var(--fs-xs); color: var(--text-2); cursor: pointer; }
.cli-focus { width: 100%; font-size: var(--fs-sm); }
.cli-actions { display: flex; align-items: center; gap: 6px 8px; flex-wrap: wrap; }
.cli-err, .cli-stale { margin: 0; font-size: var(--fs-xs); overflow-wrap: anywhere; }
.cli-result { display: flex; flex-direction: column; gap: 12px; padding-top: 10px; border-top: var(--bd); }
.cli-summary p { margin: 0 0 4px; font-size: var(--fs-sm); color: var(--text); line-height: 1.6; }
.cli-summary small { font-size: var(--fs-xs); color: var(--text-2); }
.cli-block h3 { margin: 0 0 6px; font-size: var(--fs-sm); color: var(--ink); font-weight: 600; }
.cli-card { padding: 8px 10px; border: var(--bd); border-radius: var(--r-sm); background: var(--surface); display: flex; flex-direction: column; gap: 4px; }
.cli-card + .cli-card { margin-top: 6px; }
.cli-card-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.cli-pick { display: inline-flex; align-items: center; cursor: pointer; }
.cli-mpn { font-size: var(--fs-sm); color: var(--text); overflow-wrap: anywhere; }
.cli-target { font-size: var(--fs-xs); color: var(--ink); overflow-wrap: anywhere; }
.cli-reason { margin: 0; font-size: var(--fs-xs); color: var(--text-2); line-height: 1.5; }
.cli-caution { font-size: var(--fs-xs); color: var(--warn); }
.cli-verify { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-top: 2px; padding-top: 4px; border-top: var(--separator); font-size: var(--fs-xs); }
.cli-hits { display: flex; flex-direction: column; gap: 4px; padding-top: 4px; border-top: var(--separator); }
.cli-hit-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: var(--fs-xs); color: var(--text); }
.cli-hit-row small { color: var(--text-2); }
.cli-coupon-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; padding: 6px 0; border-top: var(--separator); font-size: var(--fs-xs); }
.cli-coupon-row p { margin: 2px 0 0; color: var(--text-2); }
.cli-coupon-row b { margin: 0 6px; color: var(--text); }
.cli-coupon-row .link { white-space: nowrap; flex-shrink: 0; }
.cli-coupon-hint { display: block; margin-top: 2px; color: var(--text-3); }
.cli-steps { margin: 0; padding-left: 18px; font-size: var(--fs-xs); color: var(--text-2); line-height: 1.65; }
.cli-foot { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding-top: 8px; border-top: var(--bd); }
.cli-foot .btn { flex: 1 1 auto; }
.good { color: var(--positive); }
.bad { color: var(--danger); }
.warn { color: var(--warn); }
</style>
