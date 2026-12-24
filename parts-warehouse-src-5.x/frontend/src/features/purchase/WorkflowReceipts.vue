<script setup>
import { computed } from "vue"
import { number } from "../../flows.js"
import CategoryPicker from "../../components/CategoryPicker.vue"

const props = defineProps({ busy:String, source:{type:Object, required:true} })
const emit = defineEmits(["upload"])
const { orders, selected, order, rows, count, remaining, extra, incoming, failure, loading, checking, reload, select, fill, receive, remove } = props.source
const locked = computed(() => !!(loading.value || checking.value || props.busy))
</script>
<template>
  <p v-if="failure" role="alert" class="notice bad">{{failure}} <button class="link" :disabled="loading||!!busy" @click="reload">重试读取</button></p>
  <p v-else-if="checking" role="status" class="hint">正在核对这次实收是否已入库…</p>
  <p v-else-if="loading&&!orders.length" role="status" class="hint">正在读取待收货单…</p>
  <div v-if="!orders.length&&!failure&&!loading" class="panel blank"><svg class="ic"><use href="#i-cart"/></svg><b>暂无待收货单</b><p>在「智能配单」生成方案后点击「存为待收货单」，下单后即可在这里按实际买到的数量灵活入库。</p><button class="btn btn-sm btn-blue" @click="emit('upload')">上传 BOM 智能配单</button></div>
  <template v-else-if="orders.length">
    <div class="receipt-toolbar">
      <div class="receipt-select">
        <select :value="selected" :title="order?.name" :disabled="locked" aria-label="选择待收货单" @change="select($event.target.value)">
          <option v-for="o in orders" :key="o.id" :value="o.id">{{o.name}} · {{o.items?.length||0}} 项 · {{(o.createdAt||'').slice(0,16).replace('T',' ')}}</option>
        </select>
        <button class="btn btn-sm" :disabled="loading||!!busy" @click="reload()">{{loading?'读取中…':'刷新'}}</button>
        <button class="btn btn-sm btn-ghost" :disabled="locked||!order" @click="remove">移除此单</button>
      </div>
      <div v-if="order" class="receipt-submit">
        <div class="receipt-totals" role="status" aria-live="polite">
          <span :class="{good:!remaining}">{{remaining?'待收 '+number(remaining)+' 件':'计划已收齐'}}</span>
          <b>本次 {{number(incoming.length)}} 项 · {{number(count)}} 件</b>
          <span v-if="extra" class="warn">超计划 {{number(extra)}} 件</span>
        </div>
        <button class="btn btn-sm" :disabled="locked||!remaining" @click="fill">按计划未收数填入</button>
        <button class="btn btn-blue btn-sm" :disabled="locked||!incoming.length" @click="receive">{{busy==='wf-receive'?'正在入库…':'确认实收入库'}}</button>
      </div>
    </div>
    <div v-if="order" class="table-wrap">
      <table class="receipt-items"><thead><tr><th>批次 / 料号</th><th>计划实购</th><th>已入库</th><th>本次实际入库</th><th>分类</th><th>库位</th></tr></thead>
        <tbody><tr v-for="it in rows" :key="it.id">
          <td data-caption="批次 / 料号">{{it.model}} · {{it.code}}<small>{{[it.batchName,it.package,it.brand].filter(Boolean).join(" · ")}}</small></td>
          <td data-caption="计划实购">{{it.planned}}</td>
          <td data-caption="已入库" :class="{good:it.received>=it.planned&&it.received>0}">{{it.received}}<small v-if="it.received<it.planned">待收 {{number(it.planned-it.received)}}</small></td>
          <td data-caption="本次实际入库"><input type="number" class="short" v-model.number="it.qty" min="0" max="10000000" :disabled="locked" aria-label="本次实际入库"></td>
          <td class="receipt-category" data-caption="分类"><CategoryPicker v-model="it.sub" :item="it" :disabled="locked" with-uncat @update:model-value="it.manual=true"/><small>{{it.manual?"手动选择":it.categoryReason}}</small></td>
          <td data-caption="库位"><input class="short" v-model.trim="it.location" aria-label="收货库位" placeholder="库位" :disabled="locked"></td>
        </tr></tbody>
      </table>
    </div>
  </template>
</template>
<style scoped>
.receipt-toolbar { display:grid; gap:14px; margin:4px 0 14px; padding:14px; background:var(--surface); border:var(--bd); border-radius:10px }
.receipt-select, .receipt-submit { display:grid; grid-template-columns:minmax(0,1fr) auto auto; align-items:center; gap:8px }
.receipt-select select { width:100%; min-width:0; text-overflow:ellipsis }
.receipt-totals { display:flex; flex-wrap:wrap; gap:5px 16px; color:var(--text-2); font-size:var(--fs-sm); font-variant-numeric:tabular-nums }
.receipt-totals b { color:var(--text) }
@container purchase (max-width:620px) {
  .receipt-toolbar { padding:10px; gap:10px }
  .receipt-submit { grid-template-columns:repeat(2,minmax(0,1fr)) }
  .receipt-submit button { padding-inline:4px; white-space:normal }
  .receipt-totals { grid-column:1/-1 }
}
</style>
