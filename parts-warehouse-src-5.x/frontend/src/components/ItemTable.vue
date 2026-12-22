<script setup>
// 元件表：每个改动立即提交一次（一条账本），按元件 key 定位，不用行号。
import { computed, reactive, ref, watch } from "vue";
import { get, post } from "../api.js";
import { state, toast, ask, changed } from "../state.js";
import Modal from "./Modal.vue";
import CategoryPicker from "./CategoryPicker.vue";

const props = defineProps({ sub: { type: String, required: true } });
const UNCAT = "未分类";

const data = ref(null);
const selected = ref(new Set());
const draft = ref(null);          // 新增行
const qtyDlg = ref(null);         // {it, direction, qty, reason}
const moveDlg = ref(null);        // {dst}
const aiDlg = ref(null);          // {text, busy}
const busy = ref(false);

const id = (it) => JSON.stringify(it.key);
const fields = computed(() => data.value?.fields || []);
const hasDup = computed(() => data.value?.items.some((it) => it.dup));
const editable = (f) => !(f.key === "subcat" && props.sub !== UNCAT);
const allChecked = computed(() => data.value?.items.length && data.value.items.every((it) => selected.value.has(id(it))));
const chosen = () => data.value.items.filter((it) => selected.value.has(id(it)));

async function load() {
  try {
    data.value = await get("/api/table", { sub: props.sub });
  } catch {
    data.value = { fields: [], items: [], total_qty: 0 };
  }
  const keep = new Set(data.value.items.map(id));
  selected.value = new Set([...selected.value].filter((k) => keep.has(k)));
}
watch(() => [props.sub, state.dataVersion], load, { immediate: true });

// 一次写操作：成功后刷新所有页面；失败的提示 api.js 已弹出
async function run(path, body, done) {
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
  try {
    await post("/api/items/update", body, { quiet: true });
    toast(`已修改「${it.name}」的${f.label} · 可在「最近操作」撤回`);
    changed();
    return;
  } catch (e) {
    const canMerge = e.message.includes("可选择合并");
    if (!canMerge) toast(e.message, "error");
    else if (await ask(e.message + "。合并后数量相加、这一行消失。", { okText: "合并" })) {
      try { return await run("/api/items/update", { ...body, merge: true }, "已合并"); } catch { /* 已提示 */ }
    }
  }
  el.value = it[f.key] ?? "";
}

async function step(it, delta) {
  try {
    await run("/api/stock", { direction: delta > 0 ? "in" : "out", lines: [{ sub: props.sub, key: it.key, qty: 1 }], reason: "表格 ±1" },
      `「${it.name}」${delta > 0 ? "+1" : "−1"}`);
  } catch { /* 已提示 */ }
}

async function submitQty() {
  const d = qtyDlg.value;
  try {
    await run("/api/stock", { direction: d.direction, lines: [{ sub: props.sub, key: d.it.key, qty: d.qty }], reason: d.reason },
      `「${d.it.name}」${d.direction === "in" ? "入库" : "出库"} ${d.qty}`);
    qtyDlg.value = null;
  } catch { /* 已提示 */ }
}

function newRow(prefill = {}) {
  draft.value = Object.fromEntries(fields.value.map((f) => [f.key, prefill[f.key] ?? (f.key === "subcat" && props.sub !== UNCAT ? props.sub : "")]));
}
async function saveDraft() {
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
  selected.value = allChecked.value ? new Set() : new Set(data.value.items.map(id));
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
  try {
    await run("/api/items/move", { src: props.sub, keys: items.map((it) => it.key), dst }, `已把 ${items.length} 个元件移到「${dst}」`);
    moveDlg.value = null;
    selected.value = new Set();
  } catch { /* 已提示 */ }
}

async function mergeDup() {
  try { await run("/api/table/merge-duplicates", { sub: props.sub }, (r) => `已合并 ${r.merged} 行重复`); } catch { /* 已提示 */ }
}

async function clearTable() {
  if (!await ask(`清空「${props.sub}」整张表（${data.value.items.length} 个元件）？可在账本里撤回。`, { okText: "清空", danger: true })) return;
  try { await run("/api/table/delete", { sub: props.sub }, `已清空「${props.sub}」`); } catch { /* 已提示 */ }
}
</script>

<template>
  <div v-if="data">
    <div class="item-toolbar">
      <span class="count-badge">{{ data.items.length }} 种 · 共 {{ data.total_qty }} 件</span>
      <button class="btn btn-blue btn-sm" type="button" :disabled="!!draft" @click="newRow()"><svg class="ic" aria-hidden="true"><use href="#i-plus" /></svg> 新增</button>
      <button class="btn btn-ghost btn-sm" type="button" @click="aiDlg = { text: '', busy: false }"><svg class="ic" aria-hidden="true"><use href="#i-spark" /></svg> AI 填入</button>
      <template v-if="selected.size">
        <span class="item-toolbar-sep">已选 {{ selected.size }}</span>
        <button class="btn btn-ghost btn-sm" type="button" @click="moveDlg = { dst: '' }"><svg class="ic" aria-hidden="true"><use href="#i-folder" /></svg> {{ sub === UNCAT ? "归类到…" : "移动到…" }}</button>
        <button class="btn btn-danger btn-sm" type="button" @click="removeSelected"><svg class="ic" aria-hidden="true"><use href="#i-trash" /></svg> 删除</button>
      </template>
      <span class="item-toolbar-gap"></span>
      <button v-if="hasDup" class="btn btn-orange btn-sm" type="button" title="同名称、品牌、封装、规格的行合并为一行，数量相加；撤回只还原数量，不拆回两行" @click="mergeDup"><svg class="ic" aria-hidden="true"><use href="#i-merge" /></svg> 合并重复</button>
      <button v-if="data.items.length" class="btn btn-ghost btn-sm" type="button" @click="clearTable">清空表</button>
    </div>

    <div class="table-wrap">
      <table class="item-table">
        <thead>
          <tr>
            <th class="col-cb"><input type="checkbox" :checked="allChecked" aria-label="全选" @change="toggleAll"></th>
            <th v-for="f in fields" :key="f.key">{{ f.label }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="draft" class="new-row">
            <td class="col-cb">
              <button class="btn btn-mini btn-blue" type="button" :disabled="busy" @click="saveDraft">保存</button>
              <button class="btn btn-mini btn-ghost" type="button" @click="draft = null">取消</button>
            </td>
            <td v-for="f in fields" :key="f.key">
              <input v-model="draft[f.key]" class="cell-input cell-input-new" :disabled="!editable(f)" :placeholder="f.label" :aria-label="f.label" @keydown.enter="saveDraft">
            </td>
          </tr>
          <tr v-for="it in data.items" :key="id(it)" :class="{ 'row-dup': it.dup }">
            <td class="col-cb"><input type="checkbox" :checked="selected.has(id(it))" aria-label="选中" @change="toggle(it)"></td>
            <td v-for="f in fields" :key="f.key" :class="{ 'qty-cell': f.key === 'qty' }">
              <template v-if="f.key === 'qty'">
                <button class="qty-step" type="button" :disabled="busy" aria-label="减一" @click="step(it, -1)">−</button>
                <button class="qty-val" type="button" title="出入库指定数量" @click="qtyDlg = { it, direction: 'out', qty: 1, reason: '' }">{{ it.qty }}</button>
                <button class="qty-step" type="button" :disabled="busy" aria-label="加一" @click="step(it, 1)">+</button>
              </template>
              <input v-else-if="editable(f)" class="cell-input" :value="it[f.key]" :size="Math.max(4, String(it[f.key] || '').length + 1)"
                     :aria-label="f.label" @change="edit(it, f, $event)" @keydown.enter="$event.target.blur()">
              <span v-else class="cell-ro">{{ it[f.key] }}</span>
            </td>
          </tr>
          <tr v-if="!data.items.length && !draft"><td :colspan="fields.length + 1"><div class="empty-hint">这张表还没有元件。点「新增」或去「入库」页批量导入。</div></td></tr>
        </tbody>
      </table>
    </div>
    <p v-if="hasDup" class="hint dup-hint">标黄的行是重复元件（名称、品牌、封装、规格都一样）。</p>

    <Modal v-if="qtyDlg" @close="qtyDlg = null">
      <h3>「{{ qtyDlg.it.name }}」出入库</h3>
      <p class="hint">当前库存 {{ qtyDlg.it.qty }}</p>
      <div class="mode-seg">
        <button type="button" :class="{ active: qtyDlg.direction === 'out' }" @click="qtyDlg.direction = 'out'">出库</button>
        <button type="button" :class="{ active: qtyDlg.direction === 'in' }" @click="qtyDlg.direction = 'in'">入库</button>
      </div>
      <div class="input-field"><label>数量</label><input v-model.number="qtyDlg.qty" type="number" min="1" @keydown.enter="submitQty"></div>
      <div class="input-field"><label>原因（可选）</label><input v-model="qtyDlg.reason" type="text" placeholder="例如：XX 项目打板"></div>
      <div class="modal-actions">
        <button class="btn btn-ghost" type="button" @click="qtyDlg = null">取消</button>
        <button class="btn btn-blue" type="button" :disabled="busy" @click="submitQty">确定</button>
      </div>
    </Modal>

    <Modal v-if="moveDlg" @close="moveDlg = null">
      <h3>{{ sub === UNCAT ? "归类" : "移动" }} {{ selected.size }} 个元件</h3>
      <p class="hint">目标表里已有同一元件时数量相加。</p>
      <div class="input-field"><label>目标子分类</label><CategoryPicker v-model="moveDlg.dst" :with-uncat="sub !== UNCAT" /></div>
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
