<script setup>
// 「最近操作」浮层：和账本页同一个接口，只列还能撤回的记录。
import { ref, watch } from "vue";
import { get } from "../api.js";
import { state, go } from "../state.js";
import Modal from "./Modal.vue";
import LedgerList from "./LedgerList.vue";

const emit = defineEmits(["close"]);
const records = ref(null);
const error=ref("");
let seq=0;
async function load() {
  const id=++seq;
  error.value="";
  try {
    const result=await get("/api/ledger", { undoable: 1, limit: 15 },{quiet:true});
    if(id===seq)records.value=result.records;
  } catch(e){if(id===seq)error.value=e.message}
}
watch(() => state.dataVersion, load, { immediate: true });
</script>

<template>
  <Modal wide @close="emit('close')">
    <div class="settings-head">
      <div><span class="kicker">出入账本</span><h3>最近操作（可撤回）</h3></div>
      <button class="icon-btn" type="button" aria-label="关闭" @click="emit('close')"><svg class="ic" aria-hidden="true"><use href="#i-x" /></svg></button>
    </div>
    <div class="settings-panes">
      <p class="hint">撤回只反向那一笔的数量/字段变化，之后的出入库不会被冲掉。点一行看明细，可只撤其中几项。</p>
      <div v-if="error" class="notice bad" role="alert">{{error}} <button class="link" @click="load">重试</button></div>
      <p v-else-if="!records" role="status">正在读取最近操作…</p>
      <p v-else-if="!records.length" class="hint">暂时没有可撤回的操作。</p>
      <LedgerList v-else :records="records" compact />
    </div>
    <div class="settings-foot">
      <button class="btn btn-ghost" type="button" @click="go('ledger'); emit('close')">打开完整账本</button>
    </div>
  </Modal>
</template>
