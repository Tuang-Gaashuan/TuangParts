<script>
export const isCachedQuote = p => p.inCatalog === false || p.source === "live"
</script>

<script setup>
import { computed } from "vue"
import { localTime } from "../../format.js"

const props = defineProps({ part: {type:Object, required:true} })
const quoted = computed(() => localTime(Date.parse(props.part.quotedAt) / 1000))
</script>

<template>
  <small class="match-source">
    <template v-if="isCachedQuote(part)">
      <span>立创核价缓存</span><time v-if="quoted" :datetime="part.quotedAt">{{quoted}}</time>
    </template>
    <template v-else>PartsStudio 目录</template>
  </small>
</template>

<style scoped>
.match-source {font-variant-numeric:tabular-nums}
.match-source span {color:var(--ink)}
.match-source time {margin-inline-start:6px}
</style>
