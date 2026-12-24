<script setup>
import { computed, nextTick, onBeforeUnmount, ref } from "vue"
import { post } from "../../api.js"
import { changed, ask, toast, state } from "../../state.js"
import { newId, number, quantity } from "../../flows.js"
import StudioRisk from "../../components/StudioRisk.vue"
import CategoryPicker from "../../components/CategoryPicker.vue"

const props = defineProps({studio:Object, active:Boolean})
const emit = defineEmits(["connect"])
const project = defineModel("project", {type:String})
const busy = defineModel("busy", {type:String})
const receiving = ref(null), receiptError = ref("")
const profile = state.profileVersion
let refreshDue = false
function refreshPending() {
  if (refreshDue && props.active && state.page === "purchase" && !busy.value) {
    refreshDue = false
    read()
  }
}
defineExpose({refreshPending})
const openQty = computed(() => receiving.value?.items.reduce(
  (sum, row) => sum + Math.max(0, row.actualQuantity - row.received), 0) || 0)
const itemsIn = computed(() => receiving.value?.items.filter(row => row.qty > 0) || [])
const receiptQty = computed(() => itemsIn.value.reduce((sum,row) => sum + Number(row.qty), 0))

let mounted = true
onBeforeUnmount(() => {
  mounted = false
  if (busy.value === "read") busy.value = ""
})
async function switchProject(event) {
  const id = event.target.value
  event.target.value = project.value
  if (hasEdits() && !await ask("切换项目将清除这张收货单还没登记的输入。继续？")) return
  project.value = id
  receiving.value = null
  receiptError.value = ""
}
async function read() {
  if (!project.value || busy.value || !mounted) return
  if (hasEdits() && !await ask("重新读取会清除已填的本次实收数量和库位。继续？")) return
  busy.value = "read"
  receiptError.value = ""
  const connection = props.studio?.connection
  const id = project.value
  try {
    const result = await post("/api/studio/read", {id,connection}, {quiet:true})
    if (!mounted || id !== project.value || connection !== props.studio?.connection || profile !== state.profileVersion) return
    receiving.value = {
      ...result, req:newId(),
      items:result.items.map(item => ({...item,qty:0,location:"",sub:item.sub || "未分类"})),
    }
  } catch (e) {
    receiptError.value = e.message
  } finally {
    if (mounted) busy.value = ""
  }
}
function receiveAll() {
  for (const item of receiving.value.items) item.qty = Math.max(0,item.actualQuantity - item.received)
}
async function receive() {
  if (busy.value || !receiving.value) return
  if (receiving.value.items.some(row => row.qty !== 0 && (!quantity(row.qty) || row.qty > row.actualQuantity - row.received))) {
    return toast("本次数量必须是未收货范围内的整数","error")
  }
  const lines = itemsIn.value.map(({qty,sub,receipt,location,received}) => ({qty,sub,receipt,location,received}))
  if (!lines.length) return
  const prompt = "确认已实际收到 " + lines.length + " 行，共 " + receiptQty.value + " 件？\n将按所填分类和库位入库。"
  if (!await ask(prompt,{okText:"确认实收"}) || !mounted || busy.value) return
  busy.value = "receive"
  receiptError.value = ""
  const {req, project:projectId, sheet} = receiving.value
  try {
    await post("/api/studio/receive", {request_id:req,project:projectId,sheet,items:lines}, {quiet:true})
    changed()
    receiving.value = null
    refreshDue = true
    toast("已登记实收，可在账本核对")
  } catch (e) {
    receiptError.value = e.message
  } finally {
    busy.value = ""
  }
  // 父组件持有共享操作锁，等待 v-model 的新值传回后再读取剩余数量。
  await nextTick()
  if (mounted) refreshPending()
}
function hasEdits() {
  return receiving.value?.items.some(item => item.qty || item.location || item.manual)
}
</script>

<template>
  <template v-if="active">
    <div class="sheet breathing">
      <div class="actions">
        <select :value="project" :disabled="!!busy" class="grow" aria-label="选择工作台项目" @change="switchProject"><option value="">选择已应用方案的 PartsStudio 项目</option><option v-for="p in studio?.projects||[]" :key="p.id" :value="p.id">{{p.name}} · {{p.items}} 行 · {{p.updatedAt?.slice(0,10)}} · {{p.id.slice(0,6)}}</option></select>
        <button class="btn" :disabled="!!busy" @click="emit('connect')">刷新项目</button><button class="btn btn-blue" :disabled="!project||!!busy||!studio" @click="read">{{busy==='read'?'读取中…':'读取已保存清单'}}</button>
      </div>
      <p class="hint">只登记实际到货的数量。已收数按当前仓库、项目和工作台明细记录，跨仓库或工作台删除后重建的明细请自行核对。</p>
    </div>
    <p v-if="receiptError" role="alert" class="notice bad">{{receiptError}} <button class="link" :disabled="!!busy" @click="read">重新读取</button></p>
    <template v-if="receiving">
      <p class="warn" v-if="receiving.warning">{{receiving.warning}}</p>
      <StudioRisk :plan="receiving" :key="receiving.sheet"/>
      <div class="actions breathing"><b>{{receiving.name}}</b><span role="status">{{openQty?"待收 "+number(openQty)+" 件 · 本次 "+number(receiptQty)+" 件":"已全部收货"}}</span><span class="spacer"></span><button class="btn btn-sm" :disabled="!!busy||!openQty" @click="receiveAll">填入全部未收数</button><button class="btn btn-blue btn-sm" :disabled="!!busy||!itemsIn.length" @click="receive">{{busy==="receive"?"正在入库…":"确认实收"}}</button></div>
      <div class="table-wrap">
        <table class="receipt-items"><thead><tr><th>批次 / 料号</th><th>配单量</th><th>已收</th><th>本次实收</th><th>分类</th><th>库位</th></tr></thead>
          <tbody><tr v-for="it in receiving.items" :key="it.receipt">
            <td data-caption="批次 / 料号">{{it.model}} · {{it.code}}<small>{{[it.batchName,it.package,it.brand].filter(Boolean).join(" · ")}}</small></td><td data-caption="配单量">{{it.actualQuantity}}</td><td data-caption="已收" :class="{good:it.received===it.actualQuantity,warn:it.received>it.actualQuantity}">{{it.received}}</td>
            <td data-caption="本次实收"><input type="number" class="short" v-model.number="it.qty" min="0" :max="Math.max(0,it.actualQuantity-it.received)" :disabled="!!busy||it.received>=it.actualQuantity" aria-label="本次实收"></td>
            <td class="receipt-category" data-caption="分类"><CategoryPicker v-model="it.sub" :item="it" with-uncat @update:model-value="it.manual=true"/><small>{{it.manual?"手动选择":it.categoryReason}}</small></td><td data-caption="库位"><input class="short" v-model.trim="it.location" aria-label="收货库位" placeholder="库位" :disabled="!!busy"></td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </template>
</template>
