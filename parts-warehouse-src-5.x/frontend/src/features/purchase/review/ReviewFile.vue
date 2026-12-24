<script setup>
import { nextTick, ref } from "vue"

defineProps({ file:File, loading:Boolean, error:String })
const emit = defineEmits(["read", "clear"])
const input = ref(null), choose = ref(null), overview = ref(null), drag = ref(false)

function pick(event) {
  const files = Array.from(event.target.files)
  event.target.value = ""
  emit("read", files)
}

function drop(event) {
  drag.value = false
  emit("read", event.dataTransfer.files)
}

function clearFile() {
  emit("clear")
  nextTick(() => choose.value?.focus())
}

function focusSummary() {
  overview.value?.focus({preventScroll:true})
  overview.value?.scrollIntoView({block:"start"})
}

defineExpose({focusSummary})
</script>

<template>
  <input ref="input" type="file" accept=".csv,.tsv,.xlsx" hidden aria-label="采购表文件" @change="pick">
  <div v-if="!file" class="dropzone" :class="{over:drag}"
    @dragover.prevent="drag=true" @dragleave="drag=false" @drop.prevent="drop">
    <svg class="ic" aria-hidden="true"><use href="#i-upload"/></svg>
    <div>
      <b>选择采购表，或将文件拖到这里</b>
      <p>CSV、TSV 或 XLSX，最大 8 MB。各工作表独立试算，不合并订单。</p>
    </div>
    <button class="btn btn-blue" ref="choose" @click="input.click()">选择采购表</button>
  </div>
  <div v-else class="actions file-tools" ref="overview" tabindex="-1">
    <span class="grow" role="status">{{loading?'正在复核… ':''}}{{file.name}}</span>
    <button v-if="!loading" class="btn btn-sm" @click="input.click()">重新选表</button>
    <button class="link" @click="clearFile">清除</button>
  </div>
  <p v-if="error" role="alert" class="notice bad">{{error}}</p>
  <small class="privacy">只在本机复核。不修改原表、采购清单、库存或持券记录。</small>
  <details class="format" v-if="!file">
    <summary>采购表格式与示例</summary>
    <p>可从「示例/分批采购核对.csv」开始。首行放列名，单价填折后、用券前的人民币金额。</p>
    <p>简表至少要有「批次、型号、需求、实购」。核价时请补充采购编码、品牌、单价、起订步长、库存和券号。也可以填位号、小计、无券量、无券单价、原厂型号。</p>
    <p>不会执行工作簿里的公式或开关。表里同时有用券量和无券量时，先读取用券量，请在这里重新勾选要使用的券。</p>
    <p>也识别「渠道或批次 / 去向」「采购或取用厂号 / 采购或取用型号」「净需 / 需求」「购取 / 购或取」「询价单价 / 含折扣单价元」「券号 / 活动号」。</p>
    <p>商城批次以数字或“立创”开头，如“01 电源”。外购、库存、待询单独标明。无券量填不凑券时的采购量，数量不同时还需填无券单价。</p>
  </details>
</template>

<style scoped>
.dropzone {padding:clamp(15px,3vw,38px); margin-bottom:10px}
.dropzone b {font-size:var(--fs-base)}
.dropzone>div p {margin:3px 0 0}
.dropzone.over {border-color:var(--signal); background:var(--accent-soft)}
.privacy {display:block;margin:6px 0 12px}
.format {max-width:68em; margin-top:16px}
.file-tools {scroll-margin-top:74px; outline:none}
@container purchase (max-width:530px){
 .dropzone {gap:11px}
 .dropzone>.ic {display:none}
}
@media(prefers-reduced-motion:no-preference){
 .dropzone {transition:background-color .14s,border-color .14s}
}
</style>
