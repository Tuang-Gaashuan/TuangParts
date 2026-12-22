<script setup>
// 账本记录列表：账本页和「最近操作」浮层共用。可整笔撤回，也可勾选几项明细撤回。
import { ref } from "vue";
import { post } from "../api.js";
import { toast, ask, changed } from "../state.js";

const props = defineProps({ records: { type: Array, default: () => [] }, compact: Boolean });
const open = ref(new Set());
const picks = ref({});      // {记录 id: Set(明细序号)}
const busy = ref(false);

const KIND = { add: "新增", remove: "删除", update: "变更", bom:"新增清单" };
const cls = (r) => (r.total_delta > 0 ? "ledger-in" : r.total_delta < 0 ? "ledger-out" : "ledger-adjust");
const time = (t) => String(t || "").replace("T", " ").slice(0, 19);
const signed = (n) => (n > 0 ? "+" + n : String(n || 0));
const name = (d) => d.name || d.key?.[0] || d.after?.[0] || d.before?.[0] || "";
const table = (d) => d.table || d.subcat || "";

function toggle(r) {
  const s = new Set(open.value);
  s.has(r.id) ? s.delete(r.id) : s.add(r.id);
  open.value = s;
}
function pick(r, i) {
  const s = new Set(picks.value[r.id] || []);
  s.has(i) ? s.delete(i) : s.add(i);
  picks.value = { ...picks.value, [r.id]: s };
}

async function restore(r){
  if(!await ask("恢复这次撤回的变动？系统会再次核对当前库存。",{okText:"取消撤回"}))return;
  busy.value=true;
  try{await post("/api/ledger/restore",{id:r.id});changed();toast("已取消撤回")}catch{}finally{busy.value=false}
}
async function undo(r, idx) {
  const what = idx ? `「${r.reason || r.action}」中的 ${idx.length} 项` : `「${r.reason || r.action}」`;
  const note = r.reason?.startsWith("合并") ? "\n（合并重复的撤回只还原数量，不会拆回两行）" : "";
  if (!await ask(`撤回${what}？只反向这一笔的变化，不影响之后的操作。${note}`, { okText: "撤回" })) return;
  busy.value = true;
  try {
    const res = await post("/api/ledger/undo", { id: r.id, idx: idx || null });
    toast(res.message ? `已撤回，但：${res.message}` : `已撤回 ${what}`, res.message ? "error" : "info");
    picks.value = { ...picks.value, [r.id]: new Set() };
    changed();
  } catch { /* 已提示 */ } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="ledger-table-wrap">
    <table class="ledger-table" :class="{ 'ledger-compact': compact }">
      <thead>
        <tr><th>时间</th><th>操作</th><th>原因 / 来源</th><th class="ld-num">数量变化</th><th>明细</th><th>状态</th><th class="col-op"></th></tr>
      </thead>
      <tbody>
        <template v-for="r in records" :key="r.id">
          <tr class="ledger-row" :class="cls(r)" @click="toggle(r)">
            <td class="ld-time">{{ time(r.time) }}</td>
            <td class="ld-action">{{ r.action }}</td>
            <td class="ld-reason" :title="r.reason">{{ r.reason || "—" }}</td>
            <td class="ld-num ld-total">{{ signed(r.total_delta) }}</td>
            <td><span class="ld-detail-btn">{{ r.details.length }} 项<span class="ld-toggle-hint">{{ open.has(r.id) ? "收起" : "展开" }}</span></span></td>
            <td><span class="tag-chip" :class="{ 'tag-out': r.status === '已撤回', 'tag-neutral': r.status === '部分撤回' }">{{ r.status }}</span></td>
            <td class="col-op" @click.stop>
              <button v-if="r.undoable" class="btn btn-mini btn-ghost" type="button" :disabled="busy" @click="undo(r)"><svg class="ic" aria-hidden="true"><use href="#i-undo" /></svg> 撤回</button>
              <button v-else-if="r.can_restore" class="btn btn-mini" :disabled="busy" @click="restore(r)">取消撤回</button>
              <small v-else-if="r.source==='friends'">共享箱管理</small>
              <span v-else-if="!r.id.startsWith('L-')" class="ld-note" title="4.x 的旧记录只能查看">旧记录</span>
            </td>
          </tr>
          <tr v-if="open.has(r.id)" class="ld-detail-wrap open">
            <td colspan="7">
              <table class="ledger-detail-table">
                <thead><tr><th v-if="r.undoable&&!r.flags?.linked"></th><th>表</th><th>元件</th><th>变化</th><th class="ld-num">数量</th><th>状态</th></tr></thead>
                <tbody>
                  <tr v-for="(d, i) in r.details" :key="i">
                    <td v-if="r.undoable&&!r.flags?.linked"><input type="checkbox" :disabled="d.undone" :checked="picks[r.id]?.has(i)" aria-label="选择这项明细" @change="pick(r, i)"></td>
                    <td>{{ table(d) }}</td>
                    <td>{{ name(d) }}<span v-if="d.key?.[1]" class="ld-note">{{ d.key[1] }}</span><span v-if="d.key?.[4]" class="ld-note">{{ d.key[4] }}</span><span v-if="d.key?.[2]" class="ld-note">{{ d.key[2] }}</span></td>
                    <td>{{ KIND[d.kind] || d.kind || "—" }}</td>
                    <td class="ld-num">{{ signed(d.delta) }}</td>
                    <td>{{ d.undone ? "已撤回" : "" }}</td>
                  </tr>
                </tbody>
              </table>
              <div v-if="r.undoable && picks[r.id]?.size" class="modal-actions">
                <button class="btn btn-sm btn-danger" type="button" :disabled="busy" @click="undo(r, [...picks[r.id]])">撤回所选 {{ picks[r.id].size }} 项</button>
              </div>
            </td>
          </tr>
        </template>
        <tr v-if="!records.length"><td colspan="7" class="ld-empty">暂无记录</td></tr>
      </tbody>
    </table>
  </div>
</template>
