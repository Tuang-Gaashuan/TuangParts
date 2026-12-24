<script setup>
import { nextTick, ref, toRefs, watch } from "vue"
import { state, toast, go } from "../state.js"
import { quantity } from "../flows.js"
import ParseInput from "../components/ParseInput.vue"
import SubstituteReview from "../components/SubstituteReview.vue"
import { useProjectDraft } from "../features/outbound/useProjectDraft.js"
import { useOutboundPlan } from "../features/outbound/useOutboundPlan.js"
import { useProjectActions } from "../features/outbound/useProjectActions.js"
import { useFriendCoverage } from "../features/outbound/useFriendCoverage.js"
import AllocationTable from "../features/outbound/AllocationTable.vue"
import PlanSummary from "../features/outbound/PlanSummary.vue"
import DemandEditor from "../features/outbound/DemandEditor.vue"
import FriendReport from "../features/outbound/FriendReport.vue"

const sheet = ref(), projectName = ref()
const draft = useProjectDraft()
const {
  active, busy, dirty, project, locked, valid, invalidIndex, note, editing, saveError, showInput,
  fresh, parsed, edit, saveEdit, remove, modified, finishInput, inspect
} = draft
const { rows, id:pid, draftId, name, copies, held, remaining, conflicts } = toRefs(project)
const allocation = useOutboundPlan(draft)
const {
  plan, result, calculate, calculating, planError, friendCount, localCount, total, onlyMissing, onlyCandidates,
  substitute, canCompare, substituteRows, reviewable, issueReason, reserveReason
} = allocation
const { reconcile, save, apply, toCart } = useProjectActions(draft, allocation, projectName)
const { coverage, borrowReport, checkFriends, openOffer, useFriend, dismiss } = useFriendCoverage(draft, allocation)

function focusInvalid() {
  if (!quantity(copies.value)) return sheet.value?.querySelector('[aria-label="计划套数"]')?.focus()
  const i = invalidIndex.value
  if (i < 0) return
  if (!String(rows.value[i].item.name || "").trim()) edit(i)
  else sheet.value?.querySelector('[data-row="' + i + '"] input')?.focus()
}
function updateQuantity(i, value) {
  rows.value[i].item.qty = value === "" ? "" : Number(value)
  modified(true, true)
}

function reviewRow(i, initial) {
  const trigger = sheet.value?.querySelector('[data-row="' + i + '"] .sub-trigger')
  trigger?.scrollIntoView({block:"nearest"})
  trigger?.focus({preventScroll:true})
  substitute.value = { i, initial }
}
let focusAfterChoice = null
function updateChoice(i, selected) {
  rows.value[i].selected = selected
  modified()
  focusAfterChoice = { i, version:draft.version.value }
}
function confirmSubstitutes(candidates) {
  const { i } = substitute.value
  substitute.value = null
  const selected = {...rows.value[i].selected}
  if (candidates.length) selected.supplements = candidates.map(c => ({subcat:c.subcat, key:c.key, approved:true}))
  else delete selected.supplements
  updateChoice(i, selected)
}

watch(draftId, async () => {
  await nextTick()
  if (active.value && !rows.value.length) projectName.value?.focus()
})
watch(plan, async current => {
  if (!current) return
  await nextTick()
  if (!active.value || plan.value !== current) return
  const focus = focusAfterChoice
  focusAfterChoice = null
  if (focus?.version === draft.version.value) {
    const selected = sheet.value?.querySelector('[data-row="' + focus.i + '"] select')
    const fallback = sheet.value?.querySelector(".bom-table select") || sheet.value?.querySelector(".project-actions button")
    const target = selected || fallback
    target?.focus({preventScroll:true})
  }
  // 备料助手只携带批次和行索引。最新核料仍匹配时才展开替代料。
  const target = inspect.value
  if (!target) return
  inspect.value = null
  const i = current.rootIndices.indexOf(target.index)
  const row = result(i)
  if (current.batchId !== target.batchId || row?.item.name !== target.name || row?.supplierCode !== target.code ||
      !substituteRows.value.includes(i)) return toast("批次或候选库存已变化，请查看最新的核料结果")
  reviewRow(i)
})
</script>

<template>
<section ref="sheet" class="project-sheet">
  <div class="page-title"><div><h1>核料出库</h1>
    <p v-if="remaining">按上次未领的总量补领。数量已锁定，可更换库位或确认替代料。</p>
    <p v-else-if="held">本批已预留库存，释放后可修改需求与套数。</p>
    <p v-else>每行填单板用量，按计划套数合计。相近物料需先确认替代。</p></div>
    <div class="actions"><button class="btn" :disabled="busy" @click="go('boms')">打开项目</button><button class="btn" :disabled="busy" @click="fresh">新建需求</button></div>
  </div>
  <div class="sheet">
    <div class="actions project-fields">
      <template v-if="locked"><strong class="grow">{{name}}</strong>
        <span v-if="remaining" class="tag amber">待补领</span><span v-else-if="held" class="tag green">已预留 · {{copies}} 套</span>
      </template>
      <template v-else>
        <input v-model="name" ref="projectName" class="grow" placeholder="项目名称" aria-label="项目名称" :disabled="busy" @input="dirty=true;saveError=''" @keydown.enter.prevent="save">
        <label class="inline">计划套数 <input v-model.number="copies" class="short" type="number" min="1" aria-label="计划套数" :disabled="busy" :aria-invalid="!quantity(copies)" @input="modified(false,true)" @change="finishInput" @blur="finishInput" @keydown.enter.prevent="$event.target.blur()"></label>
      </template>
      <button v-if="!locked" class="btn" :disabled="busy" @click="edit()">＋ 手动添加</button>
      <button v-if="rows.length&&!locked" class="btn" :disabled="busy" :aria-expanded="showInput" @click="showInput=!showInput">{{showInput?"收起导入":"追加导入"}}</button>
      <button v-if="!locked" class="btn btn-blue" :disabled="busy||!valid" @click="save">{{pid?"更新项目":"保存项目"}}</button>
    </div>
    <p v-if="saveError" class="warn" role="alert">{{saveError}} <button class="link" @click="go('boms')">核对已保存项目</button></p>
    <ParseInput v-if="showInput&&!locked" :key="draftId" bom placeholder="例如 10k 0603 2个。导入 BOM 时，可按单板用量或位号计数，自动跳过不装配项。" @parsed="parsed"/>
    <p v-if="note" class="hint">{{note}}</p>
    <PlanSummary v-if="plan" :plan="plan" :remaining="remaining" :pid="pid" :held="held"
      :total="total" :local-count="localCount" :friend-count="friendCount" :substitute-rows="substituteRows"
      :busy="busy" :calculating="calculating" @review="reviewRow"/>
  </div>
  <div v-if="conflicts.length" class="sheet breathing">
    <h2>Excel 与项目记录有 {{conflicts.length}} 处差异</h2>
    <p>请先核对整张表再核料。B 至 G 列用于编辑需求，H 至 N 列是库存快照。变更物料或快照后需重选库存。</p>
    <div class="table-wrap"><table><thead><tr><th>Excel 行</th><th>字段</th><th>保存记录</th><th>表格可见值</th></tr></thead>
      <tbody><tr v-for="(c,i) in conflicts" :key="i"><td>{{c.row}}</td><td>{{c.label}}</td><td>{{c.saved||'空'}}</td><td>{{c.visible||'空'}}</td></tr></tbody>
    </table></div>
    <div class="actions">
      <button v-if="held" class="btn" :disabled="busy" @click="apply('release')">释放预留</button>
      <template v-else>
        <button class="btn btn-blue" :disabled="busy" @click="reconcile('sheet')">采用表格内容</button>
        <button class="btn" :disabled="busy" @click="reconcile('saved')">恢复保存记录</button>
      </template>
    </div>
  </div>
  <template v-else-if="rows.length">
    <div class="actions project-actions" :aria-busy="calculating||busy">
      <template v-if="plan"><b>{{remaining?'本批 '+rows.length+' 行':'可做 '+plan.kits+' / '+plan.copies+' 套'}}</b>
        <label v-if="plan.shortage" class="inline"><input type="checkbox" v-model="onlyMissing" @change="onlyCandidates=false">只看缺料</label>
        <label v-if="reviewable" class="inline"><input type="checkbox" v-model="onlyCandidates" @change="onlyMissing=false">只看替代料</label>
      </template>
      <span v-else-if="!valid" class="warn">请核对{{!quantity(copies)?"计划套数":"第 "+(invalidIndex+1)+" 行的型号和用量"}} <button class="link" @click="focusInvalid">定位</button></span>
      <span v-if="calculating" role="status" class="hint">核料中…</span>
      <span class="spacer"></span>
      <button class="btn btn-sm" :disabled="!valid||busy||calculating" @click="calculate">重新核料</button>
      <button v-if="plan?.shortage&&state.user" class="btn btn-sm" :disabled="busy||calculating" @click="checkFriends">整单找好友</button>
      <button v-if="plan?.shortage" class="btn btn-sm" :disabled="busy||calculating" @click="toCart">缺料加入采购</button>
      <button v-if="held" class="btn btn-sm" :disabled="busy" @click="apply('release')">释放预留</button>
      <button v-else-if="!remaining" class="btn btn-sm" :title="reserveReason" :disabled="busy||calculating||!!reserveReason" @click="apply('reserve')">预留库存</button>
      <button class="btn btn-sm btn-blue" :title="issueReason" :disabled="busy||!!issueReason" @click="apply(plan?.shortage?'partial':'issue')">{{plan?.shortage?"部分出库":"整单出库"}}</button>
    </div>
    <div v-if="planError" role="alert" class="notice">{{planError}} <button class="link" @click="calculate">重试</button></div>
    <p v-else-if="plan&&!calculating&&(issueReason||!remaining&&!held&&reserveReason)" class="plan-reason">{{issueReason||reserveReason}}</p>
    <AllocationTable :rows="rows" :remaining="remaining" :locked="locked" :held="held" :busy="busy"
      :calculating="calculating" :plan="plan" :only-missing="onlyMissing" :only-candidates="onlyCandidates"
      :can-compare="canCompare" :coverage="coverage" @quantity="updateQuantity" @commit="finishInput"
      @choice="updateChoice" @review="reviewRow" @friend="useFriend" @edit="edit" @remove="remove"/>
  </template>
  <SubstituteReview v-if="substitute&&result(substitute.i)" :index="substitute.i" :row="result(substitute.i)"
    :initial="substitute.initial" :held="held" :stale="result(substitute.i).review"
    @close="substitute=null" @confirm="confirmSubstitutes"/>
  <DemandEditor v-if="editing" :original="editing.original" @close="active&&(editing=null)" @save="saveEdit"/>
  <FriendReport v-if="borrowReport" :borrow-report="borrowReport" @close="dismiss" @open="openOffer"/>
</section>
</template>
