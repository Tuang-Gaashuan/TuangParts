<script setup>
import { computed, ref, watch } from "vue";
import { post } from "../api.js";
import { state, toast, changed, go, ask } from "../state.js";
import ParseInput from "../components/ParseInput.vue";

const lines = ref([]);         // [{item, candidates, pick, qty}]
const bomId = ref("");
const bomName = ref("");
const bomSource = ref("");
const reason = ref("");
const busy = ref(false);

const num = (v) => parseInt(String(v ?? "").replace(/,/g, ""), 10) || 0;
const sameKey = (c, s) => s?.subcat === c.subcat && s?.snapshot && [s.snapshot.name, s.snapshot.brand, s.snapshot.package, s.snapshot.spec].map((x) => x || "").join("|") === c.key.join("|");

function load(res) {
  lines.value = (res.results || []).map((r) => {
    const cs = r.candidates || [];
    let pick = r.saved_selected ? cs.findIndex((c) => sameKey(c, r.saved_selected)) : -1;
    if (pick < 0) pick = cs.findIndex((c) => c.match_type === "exact");
    return { item: r.item, candidates: cs, pick, qty: num(r.item.qty) || 1 };
  });
}
async function onParsed(res, kind) {
  bomId.value = "";
  bomSource.value = kind === "excel" ? "Excel" : "文本";
  busy.value = true;
  try { load(await post("/api/outbound/match", { items: res.items || [] })); } catch { /* 已提示 */ } finally { busy.value = false; }
}
// BOM 清单页「打开」把匹配结果放进 state.bom
watch(() => state.bom, (b) => {
  if (!b) return;
  bomId.value = b.id; bomName.value = b.name; bomSource.value = "BOM 清单";
  load(b);
  state.bom = null;
}, { immediate: true });

const cand = (l) => l.candidates[l.pick];
const short = (l) => (cand(l) ? Math.max(0, l.qty - num(cand(l).qty)) : l.qty);
const picked = computed(() => lines.value.filter((l) => cand(l) && l.qty > 0));
const missing = computed(() => lines.value.filter((l) => short(l) > 0));

async function stockOut() {
  const n = picked.value.length;
  if (!n || !(await ask(`从库存扣除 ${n} 种元件？`))) return;
  busy.value = true;
  try {
    const out = picked.value.map((l) => ({ sub: cand(l).subcat, key: cand(l).key, qty: Math.min(l.qty, num(cand(l).qty)) }));
    await post("/api/stock", { direction: "out", lines: out, reason: reason.value || (bomName.value ? `BOM：${bomName.value}` : "BOM 出库"), source: "bom" });
    toast(`已出库 ${n} 种 · 可在「最近操作」撤回`);
    changed();
    lines.value = [];
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
function toCart() {
  for (const l of missing.value) state.cart.push({ name: l.item.name, brand: l.item.brand || "", package: l.item.package || "", spec: l.item.spec || "", qty: short(l) });
  go("purchase");
}
async function save() {
  if (!bomName.value.trim()) return toast("先填清单名称", "error");
  busy.value = true;
  try {
    const items = lines.value.map((l) => {
      const c = cand(l);
      return { item: { ...l.item, qty: String(l.qty) }, selected: c ? { subcat: c.subcat, snapshot: { name: c.name, brand: c.brand, package: c.package, qty: c.qty, spec: c.spec } } : {} };
    });
    const r = await post("/api/boms/save", { id: bomId.value || undefined, name: bomName.value.trim(), source: bomSource.value, items });
    bomId.value = r.id;
    toast("BOM 清单已保存");
  } catch { /* 已提示 */ } finally { busy.value = false; }
}
</script>

<template>
  <section data-kicker="04 · 出库">
    <div class="detail-head">
      <h2><svg class="ic" aria-hidden="true"><use href="#i-box-out" /></svg> 出库 / BOM</h2>
      <button class="btn btn-sm" type="button" @click="go('boms')">已保存的 BOM 清单</button>
    </div>
    <p class="hint">单个元件出库在「库存」表里点数量；这里按 BOM 批量匹配出库。</p>
    <ParseInput placeholder="粘贴 BOM：每行一个元件，如 10k 0603 2个" @parsed="onParsed" />

    <template v-if="lines.length">
      <div class="item-toolbar">
        <span class="count-badge">已匹配 {{ picked.length }} / {{ lines.length }}</span>
        <span v-if="missing.length" class="dup-hint">缺料 {{ missing.length }} 项</span>
        <span class="item-toolbar-gap"></span>
        <input v-model="bomName" placeholder="清单名称" style="width:160px">
        <button class="btn btn-sm" type="button" :disabled="busy" @click="save">{{ bomId ? "更新清单" : "存为 BOM 清单" }}</button>
        <span class="item-toolbar-sep"></span>
        <input v-model="reason" placeholder="出库原因（可选）" style="width:160px">
        <button class="btn btn-sm" type="button" :disabled="!missing.length" @click="toCart">缺料加入采购</button>
        <button class="btn btn-blue btn-sm" type="button" :disabled="busy || !picked.length" @click="stockOut">确认出库</button>
      </div>
      <div class="table-wrap">
        <table class="item-table">
          <thead><tr><th>需求</th><th>封装</th><th>规格</th><th>需要</th><th>库存匹配</th><th>库存</th><th>缺</th></tr></thead>
          <tbody>
            <tr v-for="(l, i) in lines" :key="i" :class="{ 'row-dup': short(l) > 0 }">
              <td>{{ l.item.name }}</td><td>{{ l.item.package }}</td><td class="cell-ro">{{ l.item.spec }}</td>
              <td><input v-model.number="l.qty" class="cell-input" type="number" min="0" style="width:70px"></td>
              <td>
                <select v-model="l.pick">
                  <option :value="-1">— 不从库存出 —</option>
                  <option v-for="(c, j) in l.candidates" :key="j" :value="j">
                    {{ c.match_type === "exact" ? "✓" : "≈" }} {{ c.subcat }} · {{ c.name }} {{ c.brand }} {{ c.package }}{{ c.pkg_note ? `（${c.pkg_note}）` : "" }}
                  </option>
                </select>
              </td>
              <td class="ld-num">{{ cand(l)?.qty ?? "" }}</td>
              <td class="ld-num">{{ short(l) || "" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>
