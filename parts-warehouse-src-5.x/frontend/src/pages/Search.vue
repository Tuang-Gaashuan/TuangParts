<script setup>
import { computed, nextTick } from "vue"
import { state, go, locate, findFriend } from "../state.js"
import { number, partText } from "../flows.js"
import { available, pieces, useStockSearch } from "../components/stock.js"
import InventoryScope from "../components/InventoryScope.vue"

const query = computed(() => state.q.trim())
const { result, error, pending, more, run } = useStockSearch(query, 200, computed(()=>state.stockScope))

function focusSearch() {
  document.querySelector(".omnibox input")?.focus()
}
function navigate(e) {
  if (e.key === "Escape") return focusSearch()
  if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return
  e.preventDefault()
  const button = e.target.closest(".workspace-search-result")
  if (!button) return
  const list = e.currentTarget
  if (e.key === "ArrowUp" && !button.previousElementSibling) return focusSearch()
  const next = {
    ArrowUp: button.previousElementSibling, ArrowDown: button.nextElementSibling,
    Home: list.firstElementChild, End: list.lastElementChild,
  }
  next[e.key]?.focus()
}
async function loadMore() {
  const count = result.value?.items.length || 0
  await run()
  if (count && !error.value) {
    await nextTick()
    document.querySelectorAll(".workspace-search-result")[count]?.focus()
  }
}
</script>

<template>
  <section class="workspace-search-page">
    <div class="workspace-search-page-head">
      <div><h1>全库搜索 <span class="search-title">{{query}}</span></h1>
        <p>空格组合型号、封装、品牌和库位。输入 0.1 µF 也能找到 100 nF。</p>
      </div>
      <InventoryScope v-model="state.stockScope"/>
      <button v-if="state.user && query && !state.inbox?.sharedCount" class="btn" @click="findFriend({name:query})">
        <svg class="ic"><use href="#i-people"/></svg>在好友库存中查找 →
      </button>
    </div>
    <div v-if="error" class="notice bad" role="alert">
      {{error}} <button class="link" :disabled="pending" @click="loadMore">重试</button>
    </div>
    <div v-if="!query" class="blank">
      <b>输入关键词开始搜索</b><button class="link" @click="focusSearch">聚焦搜索框</button>
    </div>
    <div v-else-if="result?.total === 0" class="blank">
      <b>没有匹配的元件</b>
      <p>可先去掉品牌或封装，单独搜索型号。</p>
      <div class="actions"><button class="btn" @click="focusSearch">修改关键词</button>
        <button class="btn btn-blue" @click="go('intake')">批量入库</button>
      </div>
    </div>
    <template v-else-if="result">
      <div class="workspace-search-state" role="status">
        <b>找到 {{number(result.total)}} 条</b>
        <span v-if="more">已显示 {{number(result.items.length)}} 条</span>
        <span v-if="result.shared">好友 {{number(result.shared)}} 条</span>
        <small>↑ ↓ 选物料　Enter {{result.shared?'打开物料':'定位原表'}}　Esc 返回搜索框</small>
      </div>
      <div class="result-columns" aria-hidden="true"><span>型号 / 规格</span><span>分类</span><span>{{result.shared?'库位 / 来源':'库位'}}</span><span>可用 / 在库</span></div>
      <div class="workspace-search-results" @keydown="navigate" :aria-busy="pending" aria-label="匹配物料" role="group">
        <button v-for="(it,i) in result.items" :key="it.sub + JSON.stringify(it.key) + (it.dup ? ':' + i : '')"
          class="workspace-search-result" type="button" @click="locate(it)">
          <span class="workspace-search-result-main"><b>{{it.name || "未命名物料"}}</b><span>{{partText(it)}}</span></span>
          <span class="result-category">{{it.sub}}<small v-if="it.cat && it.cat !== it.sub">{{it.cat}}</small></span>
          <span class="result-location"><span v-if="it.friend" class="shared-origin" :title="it.display+' @'+it.handle"><svg class="ic"><use href="#i-people"/></svg>{{it.display}}</span><span v-else-if="it.location" class="bin-code" :title="it.location">{{it.location}}</span><small v-else>未设库位</small></span>
          <span class="workspace-search-result-meta numeric">
            <span v-if="it.friend"><b>{{number(it.available)}}</b> · {{it.offline?'离线副本':'可领用'}}</span>
            <span v-else-if="it.sub === '未分类'"><b class="warn">待归类</b>{{it.qty ? " · " + number(pieces(it)) + " 件" : ""}}</span>
            <span v-else><b :class="{warn:!available(it)}">{{number(available(it))}}</b> / {{number(pieces(it))}}</span>
            <small v-if="it.held">已预留 {{number(it.held)}}</small>
          </span>
        </button>
      </div>
      <div v-if="more && !error" class="actions breathing">
        <button class="btn" :disabled="pending" @click="loadMore">{{pending ? "加载中…" : "加载更多"}}</button>
      </div>
    </template>
    <div v-else-if="!error" class="workspace-search-state" role="status">搜索中…</div>
  </section>
</template>
