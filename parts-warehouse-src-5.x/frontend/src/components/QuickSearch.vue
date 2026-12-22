<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"
import { state, go, locate, findFriend } from "../state.js"
import { number, partText } from "../flows.js"
import { partFilter } from "../partSearch.js"
import { available, focusSearchResult, useStockSearch } from "./stock.js"

const input = ref(null)
const query = ref("")
const show = ref(false)
const active = ref(-1)
let previous
const q = computed(() => query.value.trim())
const preview = computed(() => show.value && state.page !== "search" ? q.value : "")
const { result, error } = useStockSearch(preview, 6)

const entries = computed(() => {
  const rows = (result.value?.items || []).map(it => ({
    it, friend:it.friend, source: it.friend?it.display+" · 好友":it.location || it.sub,
    qty: it.sub === "未分类" ? "待归类" : "可用 " + number(available(it)),
  }))
  if (preview.value && state.inbox?.offers) {
    const match = partFilter(preview.value)
    let shown = 0
    for (const it of state.inbox.offers) {
      if (it.owner === state.user?.id || !match(it)) continue
      if (it.kind==="stock" && state.inbox.friends.some(f=>f.id===it.owner && f.received?.level===3 && (f.received.pickup||f.received.combined))) continue
      rows.push({ it, friend: true, source: it.display + " · 好友",
        qty: it.available == null ? "有货" : "可用 " + number(it.available) })
      if (++shown === 3) break
    }
  }
  return rows
})

watch(entries, () => { active.value = -1 })
watch(q, value => { if (state.page === "search") state.q = value })
watch(() => state.profileVersion, () => { query.value = ""; show.value = false; previous = null })
watch(() => state.page, page => {
  show.value = false
  previous = null
  query.value = page === "search" ? state.q : ""
})

function focus() {
  if (document.activeElement !== input.value) previous = document.activeElement
  input.value?.focus()
  input.value?.select()
  show.value = true
}
function choose(index) {
  if (!q.value) return
  if (state.page === "search") return focusSearchResult()
  const row = entries.value[index]
  show.value = false
  input.value?.blur()
  if (!row) go("search", { q: q.value,stockScope:"both" })
  else if (row.it.friend) locate(row.it)
  else if (row.friend) findFriend(row.it)
  else locate(row.it)
}

function handleKey(e) {
  if (e.isComposing || e.keyCode === 229) return
  if (e.key === "Escape") {
    e.preventDefault()
    if (e.repeat) return
    // 第一次 Esc 只收起建议。再次按下返回发起搜索的位置，不清空型号。
    if (!preview.value) {
      if (previous?.isConnected && previous !== document.body && !previous.closest("[inert]")) previous.focus({preventScroll:true})
      else input.value?.blur()
      previous = null
    }
    show.value = false
    active.value = -1
    return
  }
  if (!["ArrowDown", "ArrowUp"].includes(e.key)) return
  e.preventDefault()
  const up = e.key === "ArrowUp"
  if (state.page === "search") return focusSearchResult(up)
  show.value = true
  const len = entries.value.length
  if (!len) return
  active.value = active.value < 0 ? (up ? len - 1 : 0) : (active.value + (up ? -1 : 1) + len) % len
  nextTick(() => document.getElementById("quick-" + active.value)?.scrollIntoView({ block: "nearest" }))
}
function shortcut(e) {
  if (e.key !== "/" || e.isComposing || e.keyCode === 229 || e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return
  if (e.target.closest?.("input,textarea,select,[contenteditable]") || document.querySelector(".modal,.mobile-open")) return
  e.preventDefault()
  focus()
}
function dismiss(e) {
  if (!e.currentTarget.contains(e.relatedTarget)) show.value = false
}
defineExpose({ focus })
onMounted(() => window.addEventListener("keydown", shortcut))
onBeforeUnmount(() => window.removeEventListener("keydown", shortcut))
</script>

<template>
  <form role="search" @submit.prevent="choose(active)" class="omnibox" @focusout="dismiss">
    <svg class="ic"><use href="#i-search"/></svg>
    <input ref="input" v-model="query" aria-label="搜索元件" role="combobox" aria-autocomplete="list"
      :aria-expanded="!!preview" :aria-controls="preview ? 'quickMatches' : undefined"
      :aria-activedescendant="preview && active >= 0 ? 'quick-' + active : undefined"
      placeholder="型号、规格、品牌或库位" type="search" autocomplete="off" aria-keyshortcuts="Control+k Meta+k /"
      @keydown="handleKey" @input="show = true" @focus="show = true">
    <kbd>Ctrl K</kbd>
    <div v-if="preview" class="matches" @mousedown.prevent>
      <div id="quickMatches" role="listbox" aria-label="建议元件">
        <button v-for="(row,i) in entries" :key="i" :id="'quick-' + i" role="option" tabindex="-1"
          type="button" :aria-selected="i === active" @click="choose(i)" :title="[row.it.name, partText(row.it),row.source].filter(Boolean).join(' · ')">
          <svg class="ic"><use :href="row.friend ? '#i-people' : '#i-package'"/></svg>
          <span><b>{{row.it.name}}</b><small>{{partText(row.it) || row.it.sub}}</small></span>
          <span class="match-balance"><strong>{{row.qty}}</strong><small>{{row.source}}</small></span>
        </button>
      </div>
      <p v-if="error || !result || !entries.length" class="match-message" role="status">
        {{error ? "预览失败，可在全库搜索中重试" : !result ? "正在查询库存…" : "没有匹配的物料"}}
      </p>
      <button type="button" class="all-search" @click="choose(-1)">
        <span>全库搜索「{{q}}」</span><strong v-if="result?.total">{{number(result.total)}} 条</strong><kbd>Enter</kbd>
      </button>
    </div>
  </form>
</template>
