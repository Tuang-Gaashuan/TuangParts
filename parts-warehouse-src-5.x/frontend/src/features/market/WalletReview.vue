<script setup>
import { computed, nextTick, ref, toRef, watch } from "vue"
import { shortMoney } from "../../market.js"
import { changes, kind, missing, needsReview, pages, partial, suggested } from "./walletReview.js"

const props = defineProps({
  plan:{type:Object,required:true}, connected:Boolean, saving:Boolean
})
const emit = defineEmits(["fallback"])
const selected = defineModel("selected", {type:Set,required:true})
const plan = toRef(props, "plan")
const labels = { public:"未标记", held:"已领", used:"已用", ignore:"已忽略" }
const changed = computed(() => changes(plan.value))
const archive = computed(() => plan.value?.snapshot?.source === "archive")
const scan = computed(() => plan.value?.scan)
const otherCoupons = computed(() => {
  const counts = scan.value?.other
  const labels = { shipping:"运费券", industrial:"工业品券", product:"其他商品券" }
  return Object.entries(labels).filter(([key]) => counts?.[key] > 0)
    .map(([key, label]) => label + " " + counts[key] + " 张").join("、")
})
const outcome = computed(() => {
  const p = plan.value
  if (changed.value.length) return changed.value.length + " 张有变化"
  if (p?.empty && otherCoupons.value) return "未找到可同步的品牌券"
  if (p?.empty) return partial(p.scan) ? "本次未读到个人券" : "未找到可同步的个人券"
  if (!p?.rows?.length) return "未找到可同步的品牌券"
  return needsReview(p) ? "已匹配的券无变化" : "本机记录已一致"
})
const query = ref(""), visible = ref(40), category = ref("all"), choice = ref("all")
const searchBar = ref(null), choiceMenu = ref(null), itemList = ref(null)
const filters = computed(() => changed.value.length > 5 || (archive.value && changed.value.length))
const groups = computed(() => {
  const rows = changed.value
  const counts = {all:rows.length, regular:0, condition:0, state:0}
  for (const row of rows) counts[kind(row)]++
  return [["all","全部"],["regular","普通券"],["condition","需确认资格"],["state","状态变更"]]
    .map(([id,title]) => ({id,title,count:counts[id]})).filter(g => g.count)
})
const matches = (r,term) => !term || [r.id,r.name,r.brand].some(x => x && String(x).toLowerCase().includes(term))
const found = computed(() => {
  const term = query.value.trim().toLowerCase()
  return changed.value.filter(r => (category.value === "all" || kind(r) === category.value)
    && (choice.value === "all" || selected.value.has(r.key) === (choice.value === "selected"))
    && matches(r,term))
})
const recommended = computed(() => suggested(plan.value))
const canRestore = computed(() => recommended.value.some(k => !selected.value.has(k)))
function restore() { selected.value = new Set([...selected.value, ...recommended.value]) }
function selectRow(row,index,checked) {
  const keys = new Set(selected.value)
  if (checked) keys.add(row.key)
  else keys.delete(row.key)
  selected.value = keys
  if (choice.value !== "all") nextTick(() => {
    const inputs = itemList.value?.querySelectorAll("input")
    const next = inputs?.[index] || inputs?.[index-1] || choiceMenu.value
    next?.focus({preventScroll:true})
  })
}
const detailQueries = ref({}), detailLimits = ref({})
const details = computed(() => {
  const same = plan.value?.rows?.filter(r => r.current === r.status) || []
  return [
    ["missing",missing(scan.value),"张已领券本次未见，保留原记录"],
    ["unmatched",plan.value?.unmatched || [],"张未匹配，保持原状"],
    ["same",same,"张与本机一致"]
  ].filter(([,rows]) => rows.length).map(([id,rows,title]) => {
    const term = detailQueries.value[id]?.trim().toLowerCase()
    const filtered = term ? rows.filter(r => matches(r,term)) : rows
    const limit = detailLimits.value[id] || 30
    return {id,title,count:rows.length,rows:filtered.slice(0,limit),left:filtered.length-limit}
  })
})
const skipped = computed(() => archive.value ? plan.value.snapshot.total - plan.value.rows.length - plan.value.unmatched.length : 0)
watch([query,category,choice], () => {
  visible.value = 40
  const root = searchBar.value?.parentElement
  const previous = searchBar.value?.previousElementSibling
  if (root && previous) {
    const bottom = previous.getBoundingClientRect().bottom - root.getBoundingClientRect().top
    // 展开「与本机一致」等长列表后，切换筛选也要能立即看到匹配券。
    if (bottom < -14 || bottom > root.clientHeight / 3) root.scrollTop += bottom + 14
  }
})
</script>

<template>
  <template v-if="archive">
    <p role="status">券包表共 {{plan.snapshot.total}} 行，匹配 {{plan.rows.length}} 张品牌券，{{changed.length}} 张待确认。</p>
    <small v-if="skipped">已跳过 {{skipped}} 行非品牌商品券、重复记录或资料不全的券。</small>
    <p v-if="changed.length" class="warn">历史记录可能已过时。请只勾选在商城确认仍可用的券。</p>
  </template>
  <template v-else>
    <p role="status">
      {{plan.snapshot?.source==='paste'?'粘贴券面':'官网券面'}}<template v-if="scan?.pages"> · 已读取 {{pages(scan)}} 页</template><template v-else-if="plan.snapshot"> · 北京时间 {{ new Date(plan.snapshot.capturedAt).toLocaleTimeString("zh-CN",{hour12:false,timeZone:'Asia/Shanghai'}) }}</template><template v-if="scan && plan.rows?.length"> · 匹配 {{plan.rows.length}} 张品牌券</template> · <b>{{outcome}}</b>
    </p>
    <small v-if="otherCoupons">另有{{otherCoupons}}，未计入元器件品牌券抵扣。</small>
    <div v-if="scan && (partial(scan) || scan.skipped || scan.reason)" class="wallet-partial">
      <b v-if="partial(scan)">仅读取了部分页面</b>
      <span v-if="scan.skipped">跳过 {{scan.skipped}} 张未识别的券</span>
      <small v-if="scan.reason">{{scan.reason}}</small>
      <div v-if="connected" class="wallet-partial-actions">
        <button class="link" :disabled="saving" @click="emit('fallback','extension')">改用浏览器扩展</button>
        <button class="link" :disabled="saving" @click="emit('fallback','paste')">粘贴单张券面</button>
      </div>
    </div>
    <small v-if="!changed.length">{{ needsReview(plan) ? "请在商城复核，或重新读取。" : "" }}持券记录未变。</small>
  </template>
  <div v-if="details.length" class="wallet-details">
    <details v-for="section in details" :key="section.id">
      <summary :class="{warn:section.id==='missing'}">{{section.count}} {{section.title}}</summary>
      <input v-if="section.count>10" v-model="detailQueries[section.id]" type="search"
        :aria-label="'查找'+section.title" placeholder="搜索品牌或券名" @input="detailLimits[section.id]=30">
      <small v-if="!section.rows.length">没有符合的券</small>
      <div v-for="(item,i) in section.rows" :key="item.key || i" class="wallet-detail">
        <span>{{item.name}}<small v-if="item.brand && !item.name.includes(item.brand)">{{item.brand}}</small></span>
        <small v-if="item.reason">{{item.reason}}</small>
        <small v-else>满 {{shortMoney(item.threshold)}} 减 {{shortMoney(item.amount)}} · {{labels[item.current] || '已领'}}</small>
      </div>
      <button v-if="section.left>0" class="link" @click="detailLimits[section.id]=(detailLimits[section.id]||30)+30">再显示 {{Math.min(30,section.left)}} 张</button>
    </details>
  </div>
  <div v-if="filters" ref="searchBar" class="wallet-tools">
    <div class="wallet-search">
      <input v-model="query" type="search" aria-label="筛选优惠券" :placeholder="archive?'搜索品牌、券名或活动编号':'搜索品牌或券名'" :disabled="saving">
      <select ref="choiceMenu" aria-label="按勾选状态筛选" v-model="choice" :disabled="saving">
        <option value="all">全部状态</option>
        <option value="selected">已选 {{selected.size}}</option>
        <option value="unselected">未选 {{changed.length-selected.size}}</option>
      </select>
    </div>
    <div v-if="groups.length>1" role="group" aria-label="按券类型筛选" class="wallet-types">
      <button v-for="g in groups" :key="g.id" :aria-pressed="category===g.id" :disabled="saving"
        @click="category=g.id">{{g.title}} <span>{{g.count}}</span></button>
    </div>
    <div class="wallet-counts">
      <small role="status">共选 {{selected.size}} / {{changed.length}} 张 · 筛出 {{found.length}} 张</small>
      <div class="wallet-actions">
        <button class="link" :disabled="saving || !selected.size" @click="selected=new Set()">清空选择</button>
        <button v-if="recommended.length" class="link" :disabled="saving || !canRestore" @click="restore"
          title="补选全部建议的普通券，保留逐张勾选的券">恢复建议</button>
      </div>
    </div>
  </div>
  <div v-if="changed.length" ref="itemList" class="wallet-items">
    <small v-if="!found.length">没有符合的券 <button class="link" @click="query='';choice=category='all'">重置筛选</button></small>
    <label v-for="(row,index) in found.slice(0,visible)" :key="row.key">
      <input type="checkbox" :checked="selected.has(row.key)" @change="selectRow(row,index,$event.target.checked)" :disabled="saving">
      <span><b>{{row.name}}</b><small>满 {{shortMoney(row.threshold)}} 减 {{shortMoney(row.amount)}}</small>
        <small v-if="archive">活动 {{row.id}} · 有效至 {{row.end.slice(0,10)}}</small>
        <small v-if="row.condition" class="warn">勾选即确认符合{{ row.condition }}条件</small>
      </span>
      <span>{{ labels[row.current] }} → <b>{{labels[row.status]}}</b></span>
    </label>
    <button v-if="found.length>visible" class="link" @click="visible+=40">再显示 {{Math.min(40,found.length-visible)}} 张</button>
  </div>
  <small v-if="changed.length">只更新勾选项，未读到的券保持原状。实际抵扣以结算为准。</small>
</template>

<style scoped>
.wallet-tools {display:grid; gap:8px; background:var(--surface); padding:6px 0; border-bottom:var(--bd)}
.wallet-search,.wallet-counts,.wallet-types {display:flex; align-items:center; flex-wrap:wrap; gap:4px 10px}
.wallet-search input {min-width:0; flex:1 1 126px}
.wallet-search select {flex:0 1 auto; width:auto; max-width:100%; min-width:104px}
.wallet-counts {justify-content:space-between}
.wallet-tools button {min-height:28px; font-size:var(--fs-xs)}
.wallet-tools .link:disabled {color:var(--text-3); text-decoration:none}
.wallet-types {gap:5px; font-variant-numeric:tabular-nums}
.wallet-types button {border-radius:6px; padding:4px 10px; color:var(--text-2); background:var(--surface-2)}
.wallet-types button:hover {color:var(--ink); background:var(--surface-3)}
.wallet-types button[aria-pressed=true] {color:var(--ink); background:var(--accent-soft); box-shadow:inset 0 0 0 1px var(--accent-line)}
.wallet-types span {margin-left:3px}
.wallet-tools + .wallet-items {margin-top:-9px}
.wallet-items > small {padding-block:16px; text-align:center}
.wallet-items > small button {margin-left:8px}
.wallet-details details+details {border-top:0}
.wallet-details details[open] summary {margin-bottom:7px}
.wallet-details input {width:100%}
.wallet-detail {display:flex; align-items:center; flex-wrap:wrap; justify-content:space-between; gap:2px 12px;
  padding:7px 0; color:var(--text); border-bottom:var(--separator)}
.wallet-detail:last-child {border:0}
.wallet-partial {display:flex; flex-wrap:wrap; gap:3px 12px; border-left:3px solid var(--warn); padding-left:10px}
.wallet-partial small {flex-basis:100%}
.wallet-partial-actions {display:flex; flex-wrap:wrap; gap:6px 14px; flex-basis:100%; margin-top:4px}
.wallet-partial b,.wallet-partial span {color:var(--warn)}
.wallet-items label {display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:10px; padding:11px 0; cursor:pointer; border-bottom:var(--bd)}
.wallet-items label > span:last-child {font-size:var(--fs-xs)}
.wallet-long + .wallet .wallet-items label:hover {background:var(--surface-2)}
@media(min-height:600px) and (min-width:500px) {
 .wallet-tools {position:sticky; top:-4px; z-index:1}
 .wallet-items label {scroll-margin-top:155px}
}
@media(max-width:499px) {
 .wallet-types button {padding:4px 7px}
 .wallet-long + .wallet .wallet-types {display:grid; grid-template-columns:repeat(2,minmax(0,1fr))}
 .wallet-search {gap:6px}
 .wallet-search input,.wallet-search select {font-size:var(--fs-xs)}
 .wallet-tools button {min-height:32px}
}
@media(max-width:470px) { .wallet-items label {grid-template-columns:auto minmax(0,1fr)} .wallet-items label > span:last-child {grid-column:2} }
</style>
