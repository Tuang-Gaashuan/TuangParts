<script setup>
// 「最近操作」浮层：和账本页同一个接口，只列还能撤回的记录。
import { ref, watch } from "vue";
import { get } from "../api.js";
import { state, go } from "../state.js";
import Modal from "./Modal.vue";
import LedgerList from "./LedgerList.vue";

const emit = defineEmits(["close"]);
const records = ref(null);
async function load() {
  try { records.value = (await get("/api/ledger", { undoable: 1, limit: 15 })).records; } catch { records.value = []; }
}
watch(() => state.dataVersion, load, { immediate: true });
</script>

<template>
  <Modal wide @close="emit('close')">
    <div class="settings-head">
      <div><span class="kicker">Recent</span><h3>最近操作（可撤回）</h3></div>
      <button class="icon-btn" type="button" aria-label="关闭" @click="emit('close')"><svg class="ic" aria-hidden="true"><use href="#i-x" /></svg></button>
    </div>
    <div class="settings-panes">
      <p class="hint">撤回只反向那一笔的数量/字段变化，之后的出入库不会被冲掉。点一行看明细，可只撤其中几项。</p>
      <LedgerList v-if="records" :records="records" compact />
    </div>
    <div class="settings-foot">
      <button class="btn btn-ghost" type="button" @click="go('ledger'); emit('close')">打开完整账本</button>
    </div>
  </Modal>
</template>
