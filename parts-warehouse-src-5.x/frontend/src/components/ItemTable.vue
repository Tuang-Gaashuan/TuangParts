<script setup>
// 元件表：每个改动立即提交一次（一条账本），按元件 key 定位，不用行号。
import { computed, nextTick, onActivated, ref, watch } from "vue";
import { get, post } from "../api.js";
import { useActiveLoad } from "../composables/useActiveLoad.js";
import { state, toast, ask, changed } from "../state.js";
import { available, pieces, shareStock } from "./stock.js";
import Refill from "./Refill.vue";
import Modal from "./Modal.vue";
import CategoryPicker from "./CategoryPicker.vue";
import AssignCategories from "./AssignCategories.vue";

const props = defineProps({ sub: { type: String, required: true } });
const UNCAT = "未分类";

const data = ref(null);
const loadError = ref("");
const retry = ref(0);
const refill=ref(null);
const selected = ref(new Set());
const draft = ref(null);          // 新增行
const qtyDlg = ref(null);         // {it, direction, qty, reason}
const moveDlg = ref(null);        // {dst}
const stapleDlg = ref(null);
const aiDlg = ref(null);          // {text, busy}
const busy = ref(false);
const draftRow=ref(null),refetching=ref(false);
const invalidQty=computed(()=>{
  const d=qtyDlg.value;
  return !d||!Number.isInteger(d.qty)||d.qty<1||(d.direction==="out"&&d.qty>available(d.it));
});

const id = (it) => JSON.stringify(it.key);
const sort=ref(""),direction=ref(1),filter=ref("");
const sorted=computed(()=>{
 const words=filter.value.toLowerCase().trim().split(/\s+/);
 const list=(data.value?.items||[]).filter(it=>words.every(text=>fields.value.some(f=>String(it[f.key]||"").toLowerCase().includes(text))));
 const k=sort.value;
 if(!k)return list;
 return list.sort((a,b)=>{
   if(k==="name"&&a.sort_value!=null&&b.sort_value!=null)return direction.value*(a.sort_value-b.sort_value);
   if(k==="qty")return direction.value*(pieces(a)-pieces(b));
   return direction.value*String(a[k]||"").localeCompare(String(b[k]||""),"zh-CN",{numeric:true,sensitivity:"base"});
 });
});
function order(k){
 direction.value=sort.value===k?-direction.value:1;
 sort.value=k;
}
let focusedJump = -1
function focusRow() {
  if (!data.value || state.page !== "browse" || !state.targetKey || focusedJump === state.itemJump) return
  const jump = state.itemJump
  filter.value = ""
  nextTick(() => {
    if (state.page !== "browse" || jump !== state.itemJump || focusedJump === jump) return
    const row = document.querySelector(".focus-row")
    if (!row) return
    focusedJump = jump
    row.scrollIntoView({behavior:"instant",block:"center"})
  })
}
watch(() => state.itemJump, focusRow)
onActivated(focusRow)
watch(filter,()=>selected.value=new Set());
const fields = computed(() => data.value?.fields || []);
const hasDup = computed(() => data.value?.items.some((it) => it.dup));
const editable = (f) => !(f.key === "subcat" && props.sub !== UNCAT);
const allChecked = computed(() => sorted.value.length && sorted.value.every((it) => selected.value.has(id(it))));
const chosen = () => data.value.items.filter((it) => selected.value.has(id(it)));

// 每张表独立挂载。同一张表连续刷新时，只接受最后一次请求。
useActiveLoad([() => props.sub, () => state.dataVersion, retry], async ([sub], _, current) => {
  refetching.value=true;
  try {
    const result = await get("/api/table", { sub }, { quiet: true });
    if (!current()) return;
    if (result.sub !== sub) throw new Error("分类已改变，请重新读取");
    data.value = result;
    loadError.value = "";
    const keep = new Set(result.items.filter(it => !it.dup).map(id));
    selected.value = new Set([...selected.value].filter(k => keep.has(k)));
    focusRow();
  } catch (e) {
    if (current()) loadError.value = e.message || "暂时无法读取库存";
    return false;
  } finally {if(current())refetching.value=false}
});

// 一次写操作：成功后刷新所有页面；失败的提示 api.js 已弹出
async function run(path, body, done) {
  if(busy.value)return;
  busy.value = true;
  try {
    const r = await post(path, body);
    toast((typeof done === "function" ? done(r) : done) + " · 可在「最近操作」撤回");
    changed();
    return r;
  } finally {
    busy.value = false;
  }
}

async function edit(it, f, ev) {
  const el = ev.target;
  const val = el.value.trim();
  if (val === String(it[f.key] ?? "")) return;
  const body = { sub: props.sub, key: it.key, fields: { [f.key]: val } };
  if(it.floor && ["name","brand","package","spec","location"].includes(f.key)){
    el.value=it[f.key]??"";
    stapleDlg.value={it,f,body,moveStaple:true};
    return;
  }
  if(!await saveEdit(it,f,body))el.value=it[f.key]??"";
}

async function confirmStaple(){
  const {it,f,body,moveStaple}=stapleDlg.value;
  stapleDlg.value=null;
  await saveEdit(it,f,{...body,moveStaple});
}

async function saveEdit(it,f,body) {
  try {
    await post("/api/items/update", body, { quiet: true });
    toast(`已修改「${it.name}」的${f.label} · 可在「最近操作」撤回`);
    changed();
    return true;
  } catch (e) {
    const canMerge = e.message.includes("可选择合并");
    if (!canMerge) toast(e.message, "error");
    else if (await ask(e.message + "。合并后数量相加、这一行消失。", { okText: "合并" })) {
      try { return await run("/api/items/update", { ...body, merge: true }, "已合并"); } catch { /* 已提示 */ }
    }
  }
  return false;
}

async function step(it, delta) {
  if(busy.value||refetching.value)return;
  try {
    await run("/api/stock", { direction: delta > 0 ? "in" : "out", lines: [{ sub: props.sub, key: it.key, qty: 1 }], reason: "表格 ±1" },
      `「${it.name}」${delta > 0 ? "+1" : "−1"}`);
  } catch { /* 已提示 */ }
}

async function submitQty() {
  if (busy.value || invalidQty.value) return;
  const d = qtyDlg.value;
  try {
    await run("/api/stock", { direction: d.direction, lines: [{ sub: props.sub, key: d.it.key, qty: d.qty }], reason: d.reason },
      `「${d.it.name}」${d.direction === "in" ? "入库" : "出库"} ${d.qty}`);
    qtyDlg.value = null;
  } catch { /* 已提示 */ }
}

function newRow(prefill = {}) {
  draft.value = Object.fromEntries(fields.value.map((f) => [f.key, prefill[f.key] ?? (f.key === "subcat" && props.sub !== UNCAT ? props.sub : "")]));
  nextTick(()=>draftRow.value?.querySelector("input")?.focus());
}
async function saveDraft() {
  if (busy.value || !draft.value) return;
  try {
    await run("/api/items/add", { sub: props.sub, item: draft.value }, `已新增「${draft.value.name}」`);
    draft.value = null;
  } catch { /* 已提示 */ }
}

async function aiFill() {
  aiDlg.value.busy = true;
  try {
    const r = await post("/api/ai/fill", { sub: props.sub, text: aiDlg.value.text });
    newRow(r.item);
    aiDlg.value = null;
    toast("AI 已填入新增行，检查后点「保存」");
  } catch {
    if (aiDlg.value) aiDlg.value.busy = false;
  }
}

function toggle(it) {
  const s = new Set(selected.value);
  s.has(id(it)) ? s.delete(id(it)) : s.add(id(it));
  selected.value = s;
}
function toggleAll() {
  selected.value = allChecked.value ? new Set() : new Set(sorted.value.map(id));
}

async function removeSelected() {
  const items = chosen();
  if (!items.length || !await ask(`删除选中的 ${items.length} 个元件？`, { okText: "删除", danger: true })) return;
  try {
    await run("/api/items/delete", { sub: props.sub, keys: items.map((it) => it.key) }, `已删除 ${items.length} 个元件`);
    selected.value = new Set();
  } catch { /* 已提示 */ }
}

async function moveSelected() {
  const dst = moveDlg.value.dst;
  if (!dst) return toast("先选目标子分类");
  const items = chosen();
  if (dst===props.sub) return toast("请选择其他子分类","error");
  try {
    await run("/api/items/move", { src: props.sub, keys: items.map((it) => it.key), dst, moveStaple:moveDlg.value.moveStaple }, `已把 ${items.length} 个元件移到「${dst}」`);
    moveDlg.value = null;
    selected.value = new Set();
  } catch { /* 已提示 */ }
}

async function mergeDup() {
  if(!await ask("合并同一库位的重复行？数量相加，备注合并。建议先导出数据包保留原表。"))return;
  try { await run("/api/table/merge-duplicates", { sub: props.sub }, (r) => `已合并 ${r.merged} 行重复`); } catch { /* 已提示 */ }
}

async function clearTable() {
  if (!await ask(`清空「${props.sub}」整张表（${data.value.items.length} 个元件）？可在账本里撤回。`, { okText: "清空", danger: true })) return;
  try { await run("/api/table/delete", { sub: props.sub }, `已清空「${props.sub}」`); } catch { /* 已提示 */ }
}
</script>

<template>
  <div v-if="loadError" class="notice bad" role="alert">
    读取「{{ sub }}」失败，{{ loadError }}
    <button class="link" @click="retry++">重试</button>
  </div>
  <div v-else-if="!data" class="blank" role="status">正在读取「{{ sub }}」…</div>
  <div v-else class="stock-editor" :aria-busy="busy||refetching">
    <div class="item-toolbar">
      <span class="count-badge" role="status">{{filter?sorted.length+' / ':''}}{{ data.items.length }} 条 · {{filter?'筛选后 '+sorted.reduce((n,it)=>n+pieces(it),0):'共 '+data.total_qty}} 件</span>
      <input type="search" v-model="filter" placeholder="筛选本表" aria-label="筛选本表" class="stock-filter">
      <button class="link" v-if="filter" @click="filter=''">清除筛选</button>
      <button class="btn btn-blue btn-sm" type="button" :disabled="!!draft" @click="newRow()"><svg class="ic" aria-hidden="true"><use href="#i-plus" /></svg> 新增</button>
      <button class="btn btn-ghost btn-sm" type="button" @click="aiDlg = { text: '', busy: false }"><svg class="ic" aria-hidden="true"><use href="#i-spark" /></svg> AI 填入</button>
      <AssignCategories v-if="sub===UNCAT&&data.items.length"/>
      <template v-if="selected.size">
        <span class="selected-count" role="status">已选 {{ selected.size }}</span>
        <button class="btn btn-ghost btn-sm" type="button" @click="moveDlg = { dst: '', moveStaple:true }"><svg class="ic" aria-hidden="true"><use href="#i-folder" /></svg> {{ sub === UNCAT ? "归类到…" : "移动到…" }}</button>
        <button class="btn btn-danger btn-sm" type="button" @click="removeSelected"><svg class="ic" aria-hidden="true"><use href="#i-trash" /></svg> 删除</button>
      </template>
      <span class="item-toolbar-gap"></span>
      <button v-if="hasDup" class="btn btn-orange btn-sm" type="button" title="同库位的同名同规格行合并为一行，数量相加；撤回只还原数量，不拆回两行" @click="mergeDup"><svg class="ic" aria-hidden="true"><use href="#i-merge" /></svg> 合并重复</button>
      <button v-if="data.items.length&&!filter" class="btn btn-ghost btn-sm" type="button" @click="clearTable">清空表</button>
    </div>

    <div class="table-wrap">
      <table class="item-table">
        <thead>
          <tr>
            <th class="col-cb"><input type="checkbox" :disabled="hasDup" :checked="allChecked" aria-label="全选" @change="toggleAll"></th>
            <th v-for="f in fields" :key="f.key" :aria-sort="sort!==f.key?'none':direction>0?'ascending':'descending'"><button :title="f.key==='name'?'按工程数值或型号排序':'排序'" @click="order(f.key)">{{ f.label }} {{sort===f.key?(direction>0?'↑':'↓'):'↕'}}</button></th>
            <th v-if="sub!==UNCAT">提醒 / 共享箱</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="draft" class="new-row" ref="draftRow">
            <td class="col-cb">
              <button class="btn btn-mini btn-blue" type="button" :disabled="busy" @click="saveDraft">保存</button>
              <button class="btn btn-mini btn-ghost" type="button" @click="draft = null">取消</button>
            </td>
            <td v-for="f in fields" :key="f.key" :data-field="f.label">
              <input v-model="draft[f.key]" class="cell-input cell-input-new" :disabled="!editable(f)||busy" :placeholder="f.label" :aria-label="f.label" @keydown.enter="!$event.isComposing&&!$event.repeat&&saveDraft()">
            </td>
          </tr>
          <tr v-for="(it,index) in sorted" :key="id(it)+(it.dup?index:'')" :class="{ 'row-dup': it.dup,'focus-row':id(it)===state.targetKey }">
            <td class="col-cb"><input type="checkbox" :disabled="it.dup" :checked="selected.has(id(it))" aria-label="选中" @change="toggle(it)"></td>
            <td v-for="f in fields" :key="f.key" :data-field="f.label" :class="{ 'qty-cell': f.key === 'qty' }">
              <template v-if="f.key === 'qty'">
                <button class="qty-step" type="button" :disabled="busy||!available(it)||it.dup" aria-label="减一" @click="step(it, -1)">−</button>
                <button class="qty-val" :disabled="it.dup||busy" type="button" title="出入库指定数量" @click="qtyDlg = { it, direction: 'out', qty: 1, reason: '' }">{{ it.qty }}</button>
                <button class="qty-step" type="button" :disabled="busy||it.dup" aria-label="加一" @click="step(it, 1)">+</button>
                <small v-if="it.held" class="warn">预留 {{it.held}} · 可用 {{available(it)}}</small>
              </template>
              <input v-else-if="editable(f)" class="cell-input" :disabled="it.dup" :value="it[f.key]" :size="Math.max(4, String(it[f.key] || '').length + 1)"
                     :aria-label="f.label" :title="it[f.key]||f.label" @change="edit(it, f, $event)" @keydown.enter="!$event.isComposing&&$event.target.blur()" @keydown.esc="!$event.isComposing&&($event.target.value=it[f.key]??'')">
              <span v-else class="cell-ro">{{ it[f.key] }}</span>
            </td>
            <td v-if="sub!==UNCAT"><div class="actions nowrap"><button class="link" :disabled="it.dup" @click="refill=it">{{it.floor?'常备 '+it.floor:'设常备'}}</button><button class="link" :disabled="it.dup||!available(it)" @click="shareStock(it)">转入</button></div></td>
          </tr>
          <tr v-if="filter&&!sorted.length"><td :colspan="fields.length+2" class="ld-empty">没有符合条件的元件</td></tr>
          <tr v-else-if="!data.items.length && !draft"><td :colspan="fields.length + 2"><div class="empty-hint">这张表还没有元件。点「新增」或去「入库」页批量导入。</div></td></tr>
        </tbody>
      </table>
    </div>
    <p v-if="hasDup" class="hint dup-hint">标黄的行是重复元件（名称、品牌、封装、规格和库位都一样）。</p>

    <Refill v-if="refill" :item="refill" @close="refill=null"/>
    <Modal v-if="qtyDlg" @close="!busy&&(qtyDlg = null)">
      <h3>「{{ qtyDlg.it.name }}」出入库</h3>
      <p class="hint">{{qtyDlg.it.location||"未设库位"}} · 在库 {{ qtyDlg.it.qty }} · 预留 {{qtyDlg.it.held||0}} · 可用 {{available(qtyDlg.it)}}</p>
      <div class="mode-seg">
        <button type="button" :class="{ active: qtyDlg.direction === 'out' }" @click="qtyDlg.direction = 'out'">出库</button>
        <button type="button" :class="{ active: qtyDlg.direction === 'in' }" @click="qtyDlg.direction = 'in'">入库</button>
      </div>
      <div class="input-field"><label>数量</label><input data-initial-focus aria-label="出入库数量" v-model.number="qtyDlg.qty" type="number" min="1" @focus="$event.target.select()" @keydown.enter="!$event.repeat&&submitQty()"></div>
      <p class="hint" role="status" v-if="Number.isInteger(qtyDlg.qty)&&qtyDlg.qty>0">
        <span v-if="qtyDlg.direction==='out'&&qtyDlg.qty>available(qtyDlg.it)" class="warn">数量超过当前可用库存</span>
        <span v-else>操作后在库 {{pieces(qtyDlg.it)+(qtyDlg.direction==='in'?qtyDlg.qty:-qtyDlg.qty)}} 件</span>
      </p>
      <div class="input-field"><label>原因（可选）</label><input v-model="qtyDlg.reason" type="text" placeholder="例如：XX 项目打板"></div>
      <div class="modal-actions">
        <button class="btn btn-ghost" type="button" :disabled="busy" @click="qtyDlg = null">取消</button>
        <button class="btn btn-blue" type="button" :disabled="busy||invalidQty" @click="submitQty">{{busy?'提交中…':'确定'}}</button>
      </div>
    </Modal>

    <Modal v-if="stapleDlg" @close="stapleDlg=null">
      <h3>「{{stapleDlg.it.name}}」的常备下限为 {{stapleDlg.it.floor}} 件</h3>
      <p>{{stapleDlg.f.label}}从「{{stapleDlg.it[stapleDlg.f.key]||"未填"}}」改为「{{stapleDlg.body.fields[stapleDlg.f.key]||"未填"}}」</p>
      <label class="inline"><input type="radio" v-model="stapleDlg.moveStaple" :value="true">常备下限随料移动</label>
      <label class="inline"><input type="radio" v-model="stapleDlg.moveStaple" :value="false">旧位置继续常备</label>
      <p class="hint">{{stapleDlg.moveStaple?"修改后按新的物料信息提醒补货。":"旧位置即使没有库存，也会继续提醒补货。"}}</p>
      <div class="modal-actions">
        <button class="btn btn-ghost" type="button" @click="stapleDlg=null">取消</button>
        <button class="btn btn-blue" type="button" :disabled="busy" @click="confirmStaple">确认修改</button>
      </div>
    </Modal>

    <Modal v-if="moveDlg" @close="moveDlg = null">
      <h3>{{ sub === UNCAT ? "归类" : "移动" }} {{ selected.size }} 个元件</h3>
      <p class="hint">目标表里已有同一元件时数量相加。</p>
      <div class="input-field"><label>目标子分类</label><CategoryPicker v-model="moveDlg.dst" :item="selected.size===1?chosen()[0]:undefined" :with-uncat="sub !== UNCAT" /></div>
      <template v-if="chosen().some(it=>it.floor)">
        <p class="hint" v-if="moveDlg.dst===UNCAT">未分类不设常备下限，旧位置会继续提醒补货。</p>
        <label class="inline" v-else><input type="checkbox" v-model="moveDlg.moveStaple">常备下限随料移动，取消勾选则旧位置继续常备</label>
      </template>
      <div class="modal-actions">
        <button class="btn btn-ghost" type="button" @click="moveDlg = null">取消</button>
        <button class="btn btn-blue" type="button" :disabled="busy" @click="moveSelected">确定</button>
      </div>
    </Modal>

    <Modal v-if="aiDlg" @close="aiDlg = null">
      <h3><svg class="ic" aria-hidden="true"><use href="#i-spark" /></svg> AI 填入「{{ sub }}」</h3>
      <p class="hint">描述元器件，例如：<code>100个 0805 10K ±1% 贴片电阻 富信</code></p>
      <textarea v-model="aiDlg.text" rows="3" placeholder="在这里输入元器件描述…"></textarea>
      <div class="modal-actions">
        <button class="btn btn-ghost" type="button" @click="aiDlg = null">取消</button>
        <button class="btn btn-blue" type="button" :disabled="aiDlg.busy || !aiDlg.text.trim()" @click="aiFill">{{ aiDlg.busy ? "解析中…" : "解析并填入" }}</button>
      </div>
    </Modal>
  </div>
</template>
