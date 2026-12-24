<script setup>
import { ref, onBeforeUnmount, onDeactivated } from "vue"
import { get } from "../../api.js"
import { state, toast } from "../../state.js"
import { partText, quantity } from "../../flows.js"
import Modal from "../../components/Modal.vue"

const props = defineProps({ initial:Object, busy:Boolean, run:Function })
defineEmits(["close"])
const selected = ref(props.initial ? { it:props.initial, qty:1 } : null)
const stock = ref(props.initial ? [props.initial] : [])
const stockQ = ref(props.initial?.name || "")
const searched = ref(false)
const loading = ref(false)
let lookupId = 0
onBeforeUnmount(() => { lookupId++ })
onDeactivated(() => { lookupId++ })

async function lookup() {
  if (loading.value || props.busy) return
  const id = ++lookupId
  const query = stockQ.value.trim()
  loading.value = true
  selected.value = null
  try {
    const result = await get("/api/search", { q:query })
    if (id !== lookupId || query !== stockQ.value.trim() || state.page !== "friends") return
    stock.value = result.items.filter(it => it.sub !== "未分类" && Number(it.qty) > Number(it.held || 0))
    searched.value = true
  } catch { /* 由请求层提示错误。 */ }
  finally { if (id === lookupId) loading.value = false }
}

function publish() {
  const { it, qty } = selected.value
  if (!quantity(qty) || qty > Number(it.qty) - (it.held || 0)) return toast("可用库存不足", "error")
  props.run("publish", { sub:it.sub, key:it.key, qty }, "已放入共享箱",
    "将 " + it.name + " × " + qty + " 从个人可用库存转入共享箱？\n好友可按权限看见这批物料。已获免审批权限的好友可直接登记领用。")
}
</script>

<template>
  <Modal wide @close="$emit('close')">
    <div class="row-title"><h3>从库存转入共享箱</h3><button class="iconbtn" @click="$emit('close')">×</button></div>
    <form class="actions breathing" @submit.prevent="lookup"><input v-model="stockQ" class="grow" required placeholder="输入型号、规格或库位"><button class="btn" :disabled="loading||busy">查找库存</button></form>
    <div v-if="searched&&!stock.length" class="blank">未找到有可用数量的已归类库存</div>
    <div class="pick-list">
      <button v-for="it in stock" :key="it.sub+JSON.stringify(it.key)" :class="{active:selected?.it===it}" @click="selected={it,qty:1}">
        <span><b>{{it.name}}</b><small>{{partText(it)}}</small></span><span>{{it.location||it.sub}} · 可用 {{Number(it.qty)-(it.held||0)}}</span>
      </button>
    </div>
    <div v-if="selected" class="actions breathing"><b>{{selected.it.name}}</b><label class="inline">转入数量<input v-model.number="selected.qty" type="number" min="1" class="short"></label><span class="spacer"></span><button class="btn btn-blue" :disabled="busy" @click="publish">确认转入</button></div>
  </Modal>
</template>
