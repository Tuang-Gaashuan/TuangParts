<script setup>
import {computed,ref} from "vue";
import {number,partText} from "../flows.js";
import Modal from "./Modal.vue";

const props=defineProps({row:Object,index:Number,initial:Object,held:Boolean,stale:Boolean});
const emit=defineEmits(["close","confirm"]);
const rows=[...props.row.confirmed,...props.row.alternatives];
const slot=c=>JSON.stringify([c.subcat,c.key]);
const checked=ref(props.row.confirmed.map(slot));
if(props.initial&&!checked.value.includes(slot(props.initial)))checked.value.push(slot(props.initial));
const gap=props.row.missing+props.row.substituted;
const selected=computed(()=>rows.filter(c=>checked.value.includes(slot(c))));
const possible=computed(()=>Math.min(gap,selected.value.reduce((n,c)=>n+c.available,0)));
const changed=computed(()=>props.stale||selected.value.length!==props.row.confirmed.length||
  props.row.confirmed.some(c=>!checked.value.includes(slot(c))));
const describe=c=>[c.name,c.code&&!c.spec?.includes(c.code)?c.code:"",partText(c)].filter(Boolean).join(" · ");
</script>

<template>
  <Modal wide @close="emit('close')">
    <div class="row-title">
      <h3>核对替代料 <small>第 {{index+1}} 行</small></h3>
      <button class="iconbtn" aria-label="关闭" @click="emit('close')">×</button>
    </div>
    <div class="sub-body">
      <div class="sub-original" :class="{pinned:!row.item.refs && describe(row.item).length<=100}">
        <b>{{describe(row.item)}}</b>
        <span v-if="row.item.refs">{{row.item.refs}}</span>
        <span>需要 {{number(row.need)}} 件 · 原料及好友已配 {{number(row.need-gap)}} 件 · 待补 {{number(gap)}} 件</span>
      </div>
      <p v-if="stale" class="warn">原先确认的部分库位已失效。确认后只保留下方勾选的库存。</p>
      <p v-if="held" class="hint">本批已预留。释放预留后可以更改替代料。</p>
      <p v-else class="hint">优先分配原料，替代料只补本行缺口。请核对参数差异和使用条件。确认后重新核料，保留原 BOM 和采购编码。</p>
      <div v-if="rows.length" class="sub-list" role="group" aria-label="替代库存">
        <label v-for="c in rows" :key="slot(c)" class="sub-option" :class="{checked:checked.includes(slot(c))}">
          <input v-model="checked" type="checkbox" :value="slot(c)" :disabled="held">
          <span>
            <b>{{describe(c)}}</b>
            <small class="good">{{c.basis}}</small>
            <small class="warn">{{c.pkg_note}}</small>
          </span>
          <span class="sub-stock">
            <b>可用 {{number(c.available)}} 件</b>
            <small>{{c.location||"未填库位"}}</small>
            <small v-if="c.held||Number(c.qty)>c.available">已预留 {{number(c.held)}} · 其他行已配 {{number(Number(c.qty)-c.available)}}</small>
          </span>
        </label>
      </div>
    </div>
    <div v-if="!held" class="modal-actions">
      <span class="sub-summary" role="status">已选 {{selected.length}} 项 · 预计补 {{number(possible)}} 件 · 仍缺 {{number(gap-possible)}} 件</span>
      <button class="btn" @click="emit('close')">取消</button>
      <button class="btn btn-blue" :disabled="!changed" @click="emit('confirm',selected)">{{changed&&!selected.length?"移除替代":"确认替代"}}</button>
    </div>
  </Modal>
</template>

<style scoped>
.sub-body {min-height:0;overflow:auto;overscroll-behavior:contain;padding:4px;margin:10px -4px -4px}
.sub-original {display:grid;gap:4px;margin:0 0 10px;overflow-wrap:anywhere}
.sub-original span {font-size:var(--fs-sm);color:var(--text-2)}
.sub-list {border:var(--separator);border-radius:var(--r-md)}
.sub-option {display:grid;grid-template-columns:auto minmax(0,1fr) minmax(110px,25%);align-items:center;gap:12px;padding:14px;cursor:pointer}
.sub-option+.sub-option {border-top:var(--separator)}
.sub-option:hover,.sub-option:focus-within {background:var(--row-hover)}
.sub-option.checked {background:var(--accent-soft)}
.sub-option span {display:grid;gap:4px;overflow-wrap:anywhere;font-size:var(--fs-sm)}
.sub-option small {color:var(--text-2)}
.sub-option .good {color:var(--positive)}
.sub-option .warn {color:var(--warn)}
.sub-option .sub-stock {text-align:right;font-variant-numeric:tabular-nums}
.sub-summary {flex:1 1 240px;color:var(--text-2);font-size:var(--fs-sm);align-self:center}
/* 在宽屏保留原料参数供滚动对照，低矮或窄窗口只固定标题和确认栏。 */
@media (min-width:621px) and (min-height:600px) {
  .sub-original.pinned {position:sticky;top:-4px;z-index:1;padding-block:4px 8px;margin-bottom:2px;background:var(--surface)}
  .sub-option input {scroll-margin-top:8em}
}
@media (max-height:480px) {
  .sub-body {margin-top:0}
  .sub-original,.sub-body .hint {margin-bottom:6px}
  .sub-option {padding-block:8px}
}
@media (max-width:620px) {
  .sub-summary {flex-basis:100%}
  .sub-option {grid-template-columns:auto minmax(0,1fr);align-items:start;padding:12px;gap:6px 10px}
  .sub-option .sub-stock {grid-column:2;display:flex;align-items:baseline;gap:6px 10px;flex-wrap:wrap;text-align:left}
  .sub-option input {margin-top:2px}
}
@media (prefers-reduced-motion:no-preference) {
  .sub-option {transition:background-color .12s ease}
}
</style>
