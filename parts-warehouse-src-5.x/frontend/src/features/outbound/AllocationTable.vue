<script setup>
import { state, ask } from "../../state.js"
import { number, partText, quantity } from "../../flows.js"

const props = defineProps({
  rows:Array, remaining:String, locked:Boolean, held:Boolean, busy:Boolean, calculating:Boolean,
  plan:Object, onlyMissing:Boolean, onlyCandidates:Boolean, canCompare:Function, coverage:Object
})
const emit = defineEmits(["edit","remove","quantity","commit","review","friend","choice"])

const result = i => props.plan?.results[i]
const sameKey = (a,b) => JSON.stringify(a) === JSON.stringify(b)

function choice(i) {
  const selected = props.rows[i].selected
  if (selected?.none) return "none"
  if (selected?.supplements?.length) return "supplements"
  if (!selected?.subcat) return "auto"
  const idx = result(i)?.candidates.findIndex(c => c.subcat === selected.subcat && (selected.key
    ? sameKey(c.key, selected.key)
    : ["name","brand","package","spec"].every(k => c[k] === (selected.snapshot?.[k] || ""))))
  return idx >= 0 && !result(i)?.review ? String(idx) : "review"
}

async function choose(i, event) {
  const next = event.target.value
  event.target.value = choice(i)
  if (next === "none" || next === "auto") return emit("choice", i, next === "none" ? {none:true} : {})
  const row = result(i)
  const c = row.candidates[Number(next)]
  if (!c || c.match_type === "blocked") return
  if (c.basis && props.canCompare(props.rows[i], i) && [...row.alternatives, ...row.confirmed].some(x =>
    x.subcat === c.subcat && sameKey(x.key, c.key))) {
    emit("review", i, c)
    return
  }
  const similar = c.match_type === "similar"
  if (similar && !await ask("请核对这项库存，确认后本行仅从此库位分配。\n" + c.name + " · "
    + partText(c) + "\n" + c.pkg_note + "\n确认允许本行使用这项替代料？", {okText:"确认替代"})) return
  if (state.page !== "outbound" || result(i) !== row || props.busy || props.calculating) return
  const { name, brand, package:pkg, spec, location, qty } = c
  emit("choice", i, {
    subcat:c.subcat, key:c.key, approved:similar, snapshot:{name, brand, package:pkg, spec, location, qty}
  })
}
</script>

<template>
  <div class="table-wrap">
    <table class="bom-table"><thead><tr><th>需求 / 型号</th><th>封装</th><th>{{remaining?"未领":"单板"}}</th><th>合计</th><th>分配方式与库位</th><th>本机已配</th><th>缺口</th><th>操作</th></tr></thead>
    <tbody><template v-for="(r,i) in rows" :key="i">
      <tr v-if="!plan || (onlyCandidates?canCompare(r,i):!onlyMissing||result(i)?.missing)" :data-row="i" :class="{'row-dup':!quantity(r.item.qty)||!r.item.name,'project-short':result(i)?.missing}">
        <td data-caption="需求" class="wrap"><b>{{r.item.name||"缺型号"}}</b><small>{{[r.item.brand,r.item.code&&!r.item.spec?.includes(r.item.code)?r.item.code:"",r.item.spec,r.item.refs].filter(Boolean).join(" · ")}}</small></td>
        <td data-caption="封装" :title="r.item.note||undefined">{{r.item.package||"—"}}<small v-if="r.item.packageInferred">由型号推断</small></td>
        <td :data-caption="remaining?'未领':'单板'"><input  :value="r.item.qty" aria-label="单板用量" class="short" type="number" min="1" :disabled="locked||busy" :aria-invalid="!quantity(r.item.qty)" @input="$emit('quantity',i,$event.target.value)" @change="$emit('commit')" @keydown.enter.prevent="$event.target.blur()"></td>
        <td data-caption="合计" class="numeric">{{result(i)?.need??"—"}}</td>
        <td data-caption="分配">
          <template v-if="result(i)">
            <select :value="choice(i)" aria-label="选择库存" :disabled="held||busy||calculating" @change="choose(i,$event)">
              <option value="auto">自动分配 · 同规格跨库位</option><option value="none">此行暂不领用</option>
              <option v-if="choice(i)==='supplements'" value="supplements" disabled>原料优先 · 已确认替代</option>
              <option v-if="choice(i)==='review'" value="review" disabled>原绑定已变化，请重新选择</option>
              <option v-for="(c,j) in result(i).candidates" :key="j" :value="String(j)" :disabled="c.match_type==='blocked'">{{c.match_type==='blocked'?'禁用':c.match_type==='similar'?'待核对':'匹配'}} · {{c.location||c.subcat}} · {{c.name}} {{partText(c)}} · 可用 {{c.qty}} {{c.pkg_note}}</option>
            </select>
            <small v-if="result(i).picks.length" class="good">{{result(i).picks.map(p=>(p.location||p.sub)+' × '+p.qty).join('，')}}</small>
            <small v-if="result(i).review" class="warn">{{result(i).reviewReason||"原绑定需复核"}}</small>
            <template v-else-if="!result(i).picks.length">
              <small v-if="!result(i).missing&&result(i).friendQty" class="good">好友实领已满足本行</small>
              <small v-else-if="r.selected?.none">已跳过本机分配</small>
              <small v-else-if="!canCompare(r,i)">{{result(i).candidates[0]?.pkg_note||"暂无可分配库存"}}</small>
            </template>
            <button v-if="canCompare(r,i)" class="link sub-trigger" :disabled="busy||calculating" @click="$emit('review',i)">
              <template v-if="r.selected?.supplements?.length">替代已配 {{number(result(i).substituted)}} 件 · 核对</template>
              <template v-else>核对替代料 · {{result(i).alternatives.length}} 项</template>
            </button>
          </template>
          <span v-else>等待核料</span>
        </td>
        <td data-caption="本机已配" class="numeric">{{result(i)?.allocated??"—"}}
          <small v-if="result(i)?.friendQty" class="good">好友 {{result(i).friendQty}}</small>
          <small class="warn" v-if="result(i)?.creditWarning">{{result(i).creditWarning}}</small></td>
        <td data-caption="缺口" :class="{warn:result(i)?.missing}" class="numeric">{{result(i)?.missing??"—"}}</td>
        <td data-caption=""><div class="actions">
          <button v-if="result(i)?.missing" class="link" :disabled="busy||calculating" @click="$emit('friend',i)">{{coverage[i]?.available?'好友可补 '+coverage[i].available:'找好友'}}</button>
          <button v-if="!locked" class="link" :disabled="busy" @click="$emit('edit',i)">编辑</button>
          <button v-if="!locked" class="iconbtn" :disabled="busy" :aria-label="'移除第 '+(i+1)+' 行'" title="移除行" @click="$emit('remove',i)">×</button>
        </div></td>
      </tr>
    </template></tbody></table>
  </div>
</template>
