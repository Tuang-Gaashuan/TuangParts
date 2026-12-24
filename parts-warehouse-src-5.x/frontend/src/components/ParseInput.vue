<script setup>
// 入库/出库共用：粘贴文本（规则/AI）或选 Excel → /api/intake/parse → emit("parsed", res, "text"|"excel")
import { ref,computed } from "vue";
import Modal from "./Modal.vue";
import { ask, toast } from "../state.js";
import { post, upload } from "../api.js";

const emit = defineEmits(["parsed"]);
const props = defineProps({
  placeholder: { type: String, default: "每行一个元件，如：10k 0603 100个" },
  bom: Boolean
});
const text = ref("");
const mode = ref("rules");
const busy = ref(false);
const fileEl = ref(null);

async function run(fn, kind) {
  if(busy.value)return;
  busy.value = true;
  try {
    if (mode.value==="ai" && !await ask("解析时可能将文字或表格明细发给设置中的模型服务。确认继续？")) return;
    const r=await fn();
    if(r.items?.length) emit("parsed", r, kind);
    else toast("没有可导入的物料，已忽略 "+(r.dropped_nc||0)+" 条不贴项","error");
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
function shortcut(e){
 if((e.ctrlKey||e.metaKey)&&e.key==="Enter"&&!e.isComposing&&!e.repeat&&text.value.trim()){
   e.preventDefault();parseText()
 }
}
const parseText = () => run(() => post("/api/intake/parse", { source: "text", text: text.value, mode: mode.value }), "text");
function parseFile(e) {
  const f = e.target.files[0];
  e.target.value = "";
  if (f) run(() => upload("/api/intake/parse", { file: f }, {mode:mode.value, purpose:props.bom?"bom":"intake"}), "excel");
}
const mapInput=ref(),mapping=ref(null);
const fields=[["name","型号 / 名称 *"],["qty","数量 *"],["package","封装"],["brand","品牌"],["spec","规格参数"],["code","立创 C 编码"],["refs","位号"],["location","库位"],["note","备注"],["sub","子分类"]];
const columns=computed(()=>{
 const d=mapping.value;
 if(!d)return [];
 const header=d.sample[d.start-2]||[],first=d.sample[d.start-1]||[];
 return Array.from({length:d.width},(_,i)=>[i,(i+1)+" · "+[header[i],first[i]].filter(Boolean).join("  /  ").slice(0,70)]);
});
async function mapFile(e){
 const f=e.target.files[0];e.target.value="";
 if(!f)return;
 busy.value=true;
 try{mapping.value={...await upload("/api/intake/parse",{file:f},{mode:"sample"}),f,fields:{}}}
 catch{}finally{busy.value=false}
}
async function mapped(){
 const {start,f,fields}=mapping.value;
 const chosen=Object.fromEntries(Object.entries(fields).filter(([k,v])=>v!==""&&v!=null));
 if(new Set(Object.values(chosen)).size!==Object.keys(chosen).length)return toast("各字段请选择不同的列","error");
 if(chosen.name==null||chosen.qty==null)return toast("请选择型号和数量列","error");
 busy.value=true;
 try{
   const r=await upload("/api/intake/parse",{file:f},{mode:"mapped",mapping:JSON.stringify({start,fields:chosen})});
   if(!r.items.length)return toast("未解析出物料，请检查列对应关系","error");
   mapping.value=null;emit("parsed",r,"excel");
 }catch{}finally{busy.value=false}
}
</script>

<template>
  <div class="parse-input">
    <textarea v-model="text" rows="4" :placeholder="props.placeholder" :disabled="busy" aria-label="物料文本" aria-keyshortcuts="Control+Enter Meta+Enter" @keydown="shortcut"></textarea>
    <div class="item-toolbar">
      <div class="mode-seg">
        <button type="button" :disabled="busy" :aria-pressed="mode==='rules'" :class="{ active: mode === 'rules' }" @click="mode = 'rules'">本机解析</button>
        <button type="button" :disabled="busy" :aria-pressed="mode==='ai'" :class="{ active: mode === 'ai' }" @click="mode = 'ai'">AI 解析</button>
      </div>
      <button class="btn btn-blue btn-sm" type="button" :disabled="busy || !text.trim()" @click="parseText">{{ busy ? "解析中…" : "解析文本" }}</button>
      <span class="item-toolbar-sep"></span>
      <button class="btn btn-sm" type="button" :disabled="busy" @click="fileEl.click()"><svg class="ic" aria-hidden="true"><use href="#i-upload" /></svg> 导入 Excel / CSV / TXT</button>
      <button class="btn btn-sm btn-ghost" type="button" :disabled="busy" @click="mapInput.click()">指定列导入</button>
      <small v-if="text.trim()">Ctrl + Enter 解析</small>
      <input ref="fileEl" type="file" accept=".xlsx,.xls,.xlsm,.csv,.txt,.tsv" hidden @change="parseFile">
      <input ref="mapInput" type="file" data-mapping accept=".xlsx,.xls,.xlsm,.csv,.txt,.tsv" hidden @change="mapFile">
    </div>
    <Modal v-if="mapping" wide @close="!busy&&(mapping=null)">
      <div class="row-title"><h3>指定列导入</h3><button class="iconbtn" aria-label="关闭" @click="mapping=null" :disabled="busy">×</button></div>
      <p class="hint">{{mapping.f.name}} · 共 {{mapping.count}} 行。请选择第一条物料所在行，列名后会显示该行样例。只用本机规则处理。</p>
      <label class="inline breathing">首条物料在第 <input type="number" v-model.number="mapping.start" class="short" min="1" :max="mapping.count" aria-label="首条物料行号"> 行</label>
      <div class="map-grid">
        <label v-for="[field,title] in fields" :key="field">{{title}}
          <select v-model="mapping.fields[field]" :aria-label="'对应'+title">
            <option :value="undefined">{{['name','qty'].includes(field)?"选择列":"忽略此字段"}}</option>
            <option v-for="[i,title] in columns" :value="i" :key="i">{{title}}</option>
          </select>
        </label>
      </div>
      <div class="modal-actions"><button type="button" class="btn" :disabled="busy" @click="mapping=null">返回</button>
      <button type="button" class="btn btn-blue" :disabled="busy||mapping.fields.name==null||mapping.fields.qty==null" @click="mapped">生成预览</button></div>
    </Modal>
  </div>
</template>
