<script setup>
import {state} from "../state.js"
defineProps({modelValue:String})
defineEmits(["update:modelValue"])
const options=[["both","全部"],["mine","我的"],["friends","好友"]]
</script>
<template>
  <div v-if="state.inbox?.sharedCount" class="stock-scope" role="group" aria-label="库存来源">
    <button type="button" v-for="[key,label] in options" :key="key" :aria-pressed="modelValue===key"
            @click="$emit('update:modelValue',key)">{{label}}</button>
    <small v-if="state.inbox.offline">{{state.inbox.warming?"同步中":"离线副本"}}</small>
  </div>
</template>
