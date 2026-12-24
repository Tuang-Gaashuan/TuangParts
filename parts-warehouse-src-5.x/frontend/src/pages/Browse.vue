<script setup>
import { computed, nextTick, ref, watch } from "vue"
import { get } from "../api.js"
import { useActiveLoad } from "../composables/useActiveLoad.js"
import { state, uiGet, uiSet, go, inventory } from "../state.js"
import ItemTable from "../components/ItemTable.vue"
import Shelf from "../components/Shelf.vue"
import AssignCategories from "../components/AssignCategories.vue"
import InventoryScope from "../components/InventoryScope.vue"

const data = ref(null)
const error = ref("")
const hide = ref(uiGet("hide_empty", "1") === "1")
const group = ref(state.group || "")
const sub = ref("")
const query = ref("")
const filter = ref(null)
const tree = ref(null)
const shelf=ref(null)
const shelfVisited = ref(!state.sub)

watch(hide, () => uiSet("hide_empty", hide.value ? "1" : "0"))
const visible = list => list.filter(c => !hide.value || !data.value?.total || c.count)
const categories = computed(() => visible(data.value?.cards || []))
const selected = computed(() => data.value?.cards.find(c => c.key === group.value))
const owner = computed(() => data.value?.cards.find(c => c.subs.some(s => s.name === state.sub)))
const unclassified = computed(() => group.value === "uncat")

// 同名子表可以挂在多个目录，/api/shelf 按第一个归属读取，每张实物表只计一次。
function physicalCategories(cards) {
  const seen = new Set()
  return cards.map(card => {
    const subs = card.subs.filter(s => !seen.has(s.name) && seen.add(s.name))
    return { ...card, subs, count: subs.reduce((sum, s) => sum + s.count, 0) }
  })
}

const load = useActiveLoad([() => state.dataVersion, () => state.stockScope, () => state.inbox?.sharedVersion],
  async ([,scope], _, current) => {
    error.value = ""
    try {
      const result = await get("/api/categories", {scope}, { quiet: true })
      if (!current()) return
      data.value = { ...result, cards: physicalCategories(result.cards) }
    } catch (e) {
      if (current()) error.value = e.message
      return false
    }
  })

function choose(key) {
  group.value = key
  sub.value = ""
  query.value = ""
  state.targetKey = null
  state.sub = ""
  state.group = key
  nextTick(() => tree.value?.querySelector(".picked")?.scrollIntoView({ block: "nearest", inline: "nearest" }))
}
function open(name) {
  state.targetKey = null
  state.sub = name
}
function resetFilter() {
  query.value = ""
  filter.value?.focus()
}

watch(() => state.groupRoute, () => choose(state.group))
watch([data, hide, () => state.sub], () => {
  if (state.sub || !data.value) return
  shelfVisited.value = true
  if (unclassified.value) {
    if (!data.value.uncat) choose("")
  } else if (group.value && !categories.value.includes(selected.value)) {
    choose("")
  } else if (sub.value && !visible(selected.value?.subs || []).some(s => s.name === sub.value)) {
    sub.value = ""
  }
})

function back() {
  if (!shelfVisited.value) {
    choose(state.sub === "未分类" ? "uncat" : owner.value?.key || "")
    return
  }
  state.targetKey = null
  state.sub = ""
}
</script>

<template>
  <section class="browse-page">
    <div class="detail-head">
      <template v-if="state.sub">
        <button class="btn btn-sm" @click="back"><svg class="ic"><use href="#i-arrow-left"/></svg> 返回</button>
        <button class="link" @click="inventory()">全部分类</button>
        <h2>{{state.sub}}</h2>
        <select v-if="owner && state.sub !== '未分类'" aria-label="切换子分类" :value="state.sub" @change="open($event.target.value)">
          <option v-for="s in owner.subs" :key="s.name" :value="s.name">{{s.name}} · {{s.mine}}</option>
        </select>
        <button v-if="state.q && state.targetKey" class="link previous-search" :title="state.q" @click="go('search')">
          返回搜索「{{state.q}}」
        </button>
      </template>
      <template v-else>
        <h2>元件库存</h2>
        <InventoryScope v-model="state.stockScope"/>
        <small v-if="data && state.inbox?.sharedCount">我的 {{data.mine}} · 好友 {{state.inbox.sharedCount}}</small>
        <small v-else-if="data">{{data.total}} 条在库 · {{data.uncat}} 条待归类</small>
      </template>
      <span class="spacer"></span>
      <button class="btn btn-blue" @click="go('intake')"><svg class="ic"><use href="#i-box-in"/></svg>批量入库</button>
    </div>
    <div v-if="error" class="notice bad" role="alert">分类读取失败，{{error}} <button class="link" @click="load">重试</button></div>
    <ItemTable v-if="state.sub" :key="state.sub" :sub="state.sub"/>
    <div v-else-if="!data && !error" class="blank" role="status">正在读取库存分类…</div>
    <div v-if="data && shelfVisited" v-show="!state.sub" class="cabinet">
      <aside class="tree" ref="tree" aria-label="库存分类">
        <div class="tree-top"><b>库存分类</b><label v-if="data.total" class="inline"><input type="checkbox" v-model="hide">隐藏空分类</label></div>
        <button :class="{picked:!group}" :aria-pressed="!group" @click="choose('')"><svg class="ic"><use href="#i-grid"/></svg><span>全部在库</span><em>{{data.total}}</em></button>
        <button v-if="data.uncat" :class="{picked:unclassified}" :aria-pressed="unclassified" @click="choose('uncat')"><svg class="ic"><use href="#i-cat-unclassified"/></svg><span>未分类</span><em class="warn">{{data.uncat}}</em></button>
        <button v-for="c in categories" :key="c.key" :class="{picked:group === c.key}" :aria-pressed="group === c.key" @click="choose(c.key)" :title="c.name">
          <svg class="ic"><use :href="c.key==='shared_other'?'#i-people':'#i-cat-' + c.key"/></svg><span>{{c.name}}</span><em>{{c.count}}</em>
        </button>
      </aside>
      <div class="shelf-main">
        <div class="shelf-tools">
          <h3>{{unclassified ? "未分类" : selected?.name || "全部在库"}}</h3>
          <select class="shelf-sub" v-if="selected && group!=='shared_other'" v-model="sub" aria-label="子分类筛选">
            <option value="">所有子分类</option>
            <option v-for="s in visible(selected.subs)" :value="s.name" :key="s.name">{{s.name}} · {{s.count}}</option>
          </select>
          <input ref="filter" type="search" placeholder="筛选名称、规格、库位…" aria-label="筛选当前分类" v-model="query"
            @keydown.down.prevent="shelf?.focusFirstRow()" @keydown.enter="!$event.isComposing&&shelf?.focusFirstRow()">
          <AssignCategories v-if="unclassified && data.uncat"/>
          <button v-if="unclassified || (sub && state.stockScope!=='friends' && selected?.subs.some(s=>s.name===sub&&s.mine))" class="btn btn-sm" @click="open(sub || '未分类')">{{state.inbox?.sharedCount?'编辑我的表':'编辑此表'}}</button>
        </div>
        <Shelf ref="shelf" :paused="!!state.sub" :kind="unclassified ? 'uncat' : 'all'" :scope="state.stockScope" :group="selected?.key || ''" :sub="sub" :query="query.trim()" @clear="resetFilter" @keydown.esc="filter?.focus()"/>
      </div>
    </div>
  </section>
</template>
