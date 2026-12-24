<script setup>
import { onMounted, ref } from "vue"
import { toast } from "../../state.js"
import { clone, quantity } from "../../flows.js"
import Modal from "../../components/Modal.vue"

const props = defineProps({ original:Object })
const emit = defineEmits(["close", "save"])
const item = ref(props.original ? clone(props.original) : {name:"", qty:"1", package:"", brand:"", code:"", refs:"", spec:""})
const fields = [
  ["name","型号 / 数值"], ["brand","品牌"], ["package","封装"], ["qty","单板用量"],
  ["spec","规格参数"], ["code","立创 C 编码"], ["refs","位号"]
]
const editForm = ref()
onMounted(() => editForm.value?.querySelector("input")?.select())

function saveEdit() {
  const row = item.value
  if (!quantity(row.qty) || !row.name.trim()) return toast("请填写型号与正整数用量", "error")
  if (row.code && !/^C\d{3,12}$/i.test(row.code)) return toast("请检查立创 C 编码", "error")
  row.code = row.code?.toUpperCase() || ""
  const old = props.original
  if (old) {
    if (row.package !== old.package || row.name !== old.name) delete row.packageInferred
    if (row.name !== old.name) {
      delete row.sub
      delete row.subcat
      delete row.cat_key
      delete row.suggestions
    }
    if (old.code && old.code !== row.code) row.spec = String(row.spec || "").replace(old.code, "").trim()
  }
  emit("save", row)
}
</script>

<template>
  <Modal @close="$emit('close')">
    <h3>{{!original?"添加需求":"编辑需求"}}</h3>
    <form ref="editForm" class="stack bom-entry" @submit.prevent="saveEdit">
      <div class="bom-fields">
        <label v-for="[k,l] in fields" :key="k">
          <span>{{l}}<span v-if="k==='name'||k==='qty'" aria-hidden="true" class="required-mark"> *</span></span>
          <input v-model.trim="item[k]" :required="k==='name'||k==='qty'" :type="k==='qty'?'number':'text'" min="1">
        </label>
      </div>
      <div class="modal-actions"><button type="button" class="btn" @click="$emit('close')">取消</button><button class="btn btn-blue">确定</button></div>
    </form>
  </Modal>
</template>
