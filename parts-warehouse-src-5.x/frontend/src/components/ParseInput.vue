<script setup>
// 入库/出库共用：粘贴文本（规则/AI）或选 Excel → /api/intake/parse → emit("parsed", res, "text"|"excel")
import { ref } from "vue";
import { post, upload } from "../api.js";

const emit = defineEmits(["parsed"]);
const props = defineProps({ placeholder: { type: String, default: "每行一个元件，如：10k 0603 100个" } });
const text = ref("");
const mode = ref("rules");
const busy = ref(false);
const fileEl = ref(null);

async function run(fn, kind) {
  busy.value = true;
  try { emit("parsed", await fn(), kind); } catch { /* 已提示 */ } finally { busy.value = false; }
}
const parseText = () => run(() => post("/api/intake/parse", { source: "text", text: text.value, mode: mode.value }), "text");
function parseFile(e) {
  const f = e.target.files[0];
  e.target.value = "";
  if (f) run(() => upload("/api/intake/parse", { file: f }), "excel");
}
</script>

<template>
  <div class="parse-input">
    <textarea v-model="text" rows="6" :placeholder="props.placeholder" :disabled="busy"></textarea>
    <div class="item-toolbar">
      <div class="mode-seg">
        <button type="button" :class="{ active: mode === 'rules' }" @click="mode = 'rules'">规则解析</button>
        <button type="button" :class="{ active: mode === 'ai' }" @click="mode = 'ai'">AI 解析</button>
      </div>
      <button class="btn btn-blue btn-sm" type="button" :disabled="busy || !text.trim()" @click="parseText">{{ busy ? "解析中…" : "解析文本" }}</button>
      <span class="item-toolbar-sep"></span>
      <button class="btn btn-sm" type="button" :disabled="busy" @click="fileEl.click()"><svg class="ic" aria-hidden="true"><use href="#i-upload" /></svg> 选择 Excel 文件</button>
      <input ref="fileEl" type="file" accept=".xlsx,.xls,.xlsm,.csv" hidden @change="parseFile">
    </div>
  </div>
</template>
